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
