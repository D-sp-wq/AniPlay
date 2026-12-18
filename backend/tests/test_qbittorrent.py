"""qBittorrent 适配器测试：验证直连不走代理、停种参数、v4/v5 兼容及保留文件删除。"""

from urllib.parse import parse_qs

import httpx
import pytest

from app.services.downloaders.base import DownloaderError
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
        password="secret",
        transport=httpx.MockTransport(handler),
    )
    await qb.pause("abc123")
    await qb.delete("abc123", delete_files=False)

    paths = [p for p, _ in calls]
    assert "/api/v2/torrents/stop" in paths
    assert "/api/v2/torrents/pause" in paths
    delete_call = [b for p, b in calls if p == "/api/v2/torrents/delete"][0]
    assert delete_call["deleteFiles"] == ["false"]


def _login_only_client(login_response: httpx.Response) -> QBittorrentDownloader:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/auth/login"):
            return login_response
        if request.url.path.endswith("/app/version"):
            return httpx.Response(200, text="v5.2.0")
        return httpx.Response(404)

    return QBittorrentDownloader(
        base_url="http://qb.local:8081",
        username="admin",
        password="pw",
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.parametrize(
    "login_response",
    [httpx.Response(200, text="Ok."), httpx.Response(204)],
    ids=["old-qb-200-Ok", "new-qb-204"],
)
async def test_qb_login_accepts_old_and_new_success_responses(login_response):
    qb = _login_only_client(login_response)
    assert await qb.test_connection() == "v5.2.0"


@pytest.mark.parametrize(
    ("login_response", "expected"),
    [
        (httpx.Response(200, text="Fails."), "用户名或密码"),
        (httpx.Response(401), "用户名或密码"),
        (httpx.Response(403), "封禁"),
        (httpx.Response(500), "HTTP 500"),
    ],
    ids=["old-fails", "new-401", "banned-403", "server-error"],
)
async def test_qb_login_failures_give_clear_messages(login_response, expected):
    qb = _login_only_client(login_response)
    with pytest.raises(DownloaderError, match=expected):
        await qb.test_connection()


@pytest.mark.asyncio
async def test_empty_password_works_when_qb_bypasses_local_auth():
    """qBittorrent 对本机免密码时，不填密码也能用（不发登录请求）。"""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/api/v2/app/version":
            return httpx.Response(200, text="v5.3.1")
        return httpx.Response(401)

    qb = QBittorrentDownloader("http://qb", password="", transport=httpx.MockTransport(handler))
    assert await qb.test_connection() == "v5.3.1"
    assert "/api/v2/auth/login" not in seen


@pytest.mark.asyncio
async def test_empty_password_still_reports_login_failure_when_auth_required():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403 if request.url.path.endswith("version") else 401)

    qb = QBittorrentDownloader("http://qb", password="", transport=httpx.MockTransport(handler))
    with pytest.raises(DownloaderError, match="登录失败"):
        await qb.test_connection()


async def test_torrent_file_is_uploaded_instead_of_a_url():
    """手机上的 qB 不走代理：种子文件由 AniPlay 下载后直接上传，不能再把网址交给 qB。"""
    seen: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/auth/login":
            return httpx.Response(204)
        seen["body"] = request.content
        seen["type"] = request.headers["content-type"]
        return httpx.Response(200, text="Ok.")

    qb = QBittorrentDownloader("http://qb", password="x", transport=httpx.MockTransport(handler))
    await qb.add_torrent("https://mikan/x.torrent", torrent_file=b"d4:infod4:name1:aee")
    assert seen["type"].startswith("multipart/form-data")
    assert b'name="torrents"' in seen["body"] and b"d4:infod4:name1:aee" in seen["body"]
    assert b'name="urls"' not in seen["body"]


async def test_fetch_torrent_file_errors_and_validation():
    from app.services.download_service import fetch_torrent_file

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ok":
            return httpx.Response(200, content=b"d4:infod4:name1:aee")
        if request.url.path == "/html":
            return httpx.Response(200, content=b"<html>blocked</html>")
        if request.url.path == "/slow":
            raise httpx.ReadTimeout("slow")
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await fetch_torrent_file(client, "http://x/ok") == b"d4:infod4:name1:aee"
        for path, text in [("/html", "不是有效的种子"), ("/slow", "超时"), ("/missing", "失败")]:
            with pytest.raises(DownloaderError, match=text):
                await fetch_torrent_file(client, f"http://x{path}")
