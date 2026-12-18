"""qBittorrent 适配器测试：验证直连不走代理、停种参数、v4/v5 兼容及保留文件删除。"""

from urllib.parse import parse_qs

import httpx

from app.services.downloaders.qbittorrent import ANIPLAY_CATEGORY, QBittorrentDownloader


async def test_qb_client_disables_proxy_and_env(monkeypatch):
    # 即使环境变量里存在代理，qBittorrent 客户端也不能使用
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9999")

    qb = QBittorrentDownloader(base_url="http://127.0.0.1:8081")
    async with qb._client() as client:
        assert client.trust_env is False


async def test_qb_add_torrent_sets_stop_seeding_and_category():
    captured: list[tuple[str, dict[str, list[str]]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = parse_qs(request.content.decode("utf-8"))
        captured.append((request.url.path, body))
        if request.url.path == "/api/v2/auth/login":
            return httpx.Response(200, text="Ok.")
        if request.url.path == "/api/v2/torrents/add":
            return httpx.Response(200, text="Ok.")
        raise AssertionError(f"unexpected path: {request.url.path}")

    qb = QBittorrentDownloader(
        base_url="http://127.0.0.1:8081",
        username="admin",
        password="secret",
        transport=httpx.MockTransport(handler),
    )
    await qb.add_torrent("magnet:?xt=urn:btih:1234", save_path="/media/Downloads", upload_limit_kbps=500)

    assert [p for p, _ in captured] == ["/api/v2/auth/login", "/api/v2/torrents/add"]
    add_data = captured[1][1]
    assert add_data["category"] == [ANIPLAY_CATEGORY]
    assert add_data["ratioLimit"] == ["0"]
    assert add_data["seedingTimeLimit"] == ["0"]
    assert add_data["savepath"] == ["/media/Downloads"]
    assert add_data["upLimit"] == [str(500 * 1024)]


async def test_qb_pause_fallback_and_delete_preserves_files():
    calls: list[tuple[str, dict[str, list[str]]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = parse_qs(request.content.decode("utf-8"))
        calls.append((request.url.path, body))
        if request.url.path == "/api/v2/auth/login":
            return httpx.Response(200, text="Ok.")
        if request.url.path == "/api/v2/torrents/stop":
            # 模拟 qBittorrent v4 没有 /stop 接口，回退到 /pause
            return httpx.Response(404)
        if request.url.path in ("/api/v2/torrents/pause", "/api/v2/torrents/delete"):
            return httpx.Response(200, text="")
        raise AssertionError(f"unexpected path: {request.url.path}")

    qb = QBittorrentDownloader(
        base_url="http://127.0.0.1:8081",
        transport=httpx.MockTransport(handler),
    )
    await qb.pause("abc123")
    await qb.delete("abc123", delete_files=False)

    paths = [p for p, _ in calls]
    assert "/api/v2/torrents/stop" in paths
    assert "/api/v2/torrents/pause" in paths
    delete_call = [b for p, b in calls if p == "/api/v2/torrents/delete"][0]
    assert delete_call["deleteFiles"] == ["false"]
