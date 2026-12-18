"""Mikan / DMHY 资源检索与聚合测试。"""

import httpx
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import Settings
from app.services.sources.base import extract_info_hash

MIKAN_RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0">
  <channel>
    <title>Mikan Project</title>
    <item>
      <title>[ANi] 葬送的芙莉莲 - 28 [1080P][Baha][CHT].mp4</title>
      <link>https://mikanani.me/Home/Episode/1234567890abcdef1234567890abcdef12345678</link>
      <pubDate>Fri, 22 Mar 2024 15:00:00 GMT</pubDate>
      <enclosure type="application/x-bittorrent" length="450000000" url="https://mikanani.me/Download/20240322/1234567890abcdef1234567890abcdef12345678.torrent" />
    </item>
  </channel>
</rss>
"""

DMHY_RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0">
  <channel>
    <title>動漫花園</title>
    <item>
      <title>[LoliHouse] 葬送的芙莉莲 - 28 [WebRip 1080p HEVC][简繁内封]</title>
      <link>https://share.dmhy.org/topics/view/1.html</link>
      <pubDate>Fri, 22 Mar 2024 16:00:00 +0800</pubDate>
      <enclosure url="magnet:?xt=urn:btih:abcdef1234567890abcdef1234567890abcdef12&amp;dn=test" type="application/x-bittorrent" length="524288000" />
    </item>
  </channel>
</rss>
"""


def test_extract_info_hash():
    assert (
        extract_info_hash(magnet="magnet:?xt=urn:btih:ABCDEF1234567890ABCDEF1234567890ABCDEF12")
        == "abcdef1234567890abcdef1234567890abcdef12"
    )
    assert (
        extract_info_hash(
            torrent_url="https://mikanani.me/Download/20240322/1234567890ABCDEF1234567890ABCDEF12345678.torrent"
        )
        == "1234567890abcdef1234567890abcdef12345678"
    )


def test_resources_search_aggregates_and_survives_partial_failure(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if "mikanani.me" in request.url.host:
            return httpx.Response(200, text=MIKAN_RSS)
        if "share.dmhy.org" in request.url.host:
            raise httpx.ConnectTimeout("dmhy timeout")
        raise AssertionError(f"unexpected url: {request.url}")

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        resp = client.get("/api/resources/search", params={"q": "芙莉莲", "source": "all"})

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["source"] == "mikan"
    assert body["items"][0]["parsed"]["subgroup"] == "ANi"
    assert body["items"][0]["parsed"]["episode"] == "28"
    assert body["items"][0]["info_hash"] == "1234567890abcdef1234567890abcdef12345678"
    assert len(body["warnings"]) == 1
    assert "DMHY" in body["warnings"][0]


def test_resources_search_dmhy_only(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert "share.dmhy.org" in request.url.host
        return httpx.Response(200, text=DMHY_RSS)

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        resp = client.get("/api/resources/search", params={"q": "芙莉莲", "source": "dmhy"})

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["source"] == "dmhy"
    assert item["magnet"].startswith("magnet:?xt=urn:btih:")
    assert item["parsed"]["codec"] == "HEVC"
    assert item["size"] == "500.0 MB"


def test_resources_search_is_cached_briefly(tmp_path, monkeypatch):
    calls = {"dmhy": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["dmhy"] += 1
        return httpx.Response(200, text=DMHY_RSS)

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    app = main_module.create_app(Settings(data_dir=tmp_path))
    params = {"q": "芙莉莲", "source": "dmhy"}
    with TestClient(app) as client:
        first = client.get("/api/resources/search", params=params)
        second = client.get("/api/resources/search", params=params)
        assert calls["dmhy"] == 1  # 第二次直接用缓存
        assert second.json() == first.json()

        client.get("/api/resources/search", params={**params, "refresh": "true"})
        assert calls["dmhy"] == 2  # 手动刷新跳过缓存


def test_resources_search_does_not_cache_partial_failure(tmp_path, monkeypatch):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectTimeout("dmhy timeout")

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        client.get("/api/resources/search", params={"q": "芙莉莲", "source": "dmhy"})
        client.get("/api/resources/search", params={"q": "芙莉莲", "source": "dmhy"})
    assert calls["n"] >= 2  # 出错的结果不缓存，下次重新查


def test_search_resources_dedupes_same_torrent_across_sites():
    import asyncio

    from app.services import sources
    from app.services.sources.base import ResourceItem
    from app.services.parser import parse_title

    title = "[ANi] 葬送的芙莉莲 - 28 [1080P][Baha][CHT].mp4"
    mikan = ResourceItem(source="mikan", title=title, torrent_url="https://x/a.torrent", info_hash="a" * 40, size=None, parsed=parse_title(title))
    dmhy = ResourceItem(source="dmhy", title=title, magnet="magnet:?xt=urn:btih:" + "a" * 40, info_hash="a" * 40, size="300.0 MB", parsed=parse_title(title))

    class Fake:
        def __init__(self, name, items):
            self.name, self.items = name, items

        async def search(self, client, keyword, limit):
            return self.items

    original = sources.SOURCES
    sources.SOURCES = {"mikan": Fake("Mikan", [mikan]), "dmhy": Fake("DMHY", [dmhy])}
    try:
        result = asyncio.run(sources.search_resources(None, keyword="芙莉莲"))
    finally:
        sources.SOURCES = original
    assert len(result.items) == 1
    item = result.items[0]
    assert item.source == "mikan"
    assert item.magnet and item.torrent_url  # 两边的下载地址合在一起
    assert item.size == "300.0 MB"


def test_format_size_ignores_placeholder_values():
    from app.services.sources.base import format_size

    assert format_size(1) is None
    assert format_size(524288000) == "500.0 MB"
