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


def test_warmup_prefetches_library_titles_for_detail_page(tmp_path, monkeypatch):
    """后台预检索：开启中的订阅、最近下载过的番先查好，详情页再检索时直接用缓存。"""
    import asyncio
    import json
    import sqlite3

    from app.services import resource_warmup

    monkeypatch.setattr(resource_warmup, "WARM_GAP_SECONDS", 0)
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.params.get("searchstr") or request.url.params.get("keyword") or "")
        if "mikan" in request.url.host:
            return httpx.Response(200, text=MIKAN_RSS)
        return httpx.Response(200, text=DMHY_RSS)

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        db = sqlite3.connect(app.state.settings.db_path)
        # 第 4 部没有详情缓存（没打开过详情页），应被跳过
        for bid, title in ((1, "葬送的芙莉莲"), (2, "暂停的番"), (3, "最近下载的番")):
            db.execute(
                "INSERT INTO metadata_cache (cache_key, payload, fetched_at, expires_at) VALUES (?, ?, ?, ?)",
                (f"bangumi:subject:v2:{bid}", json.dumps({"title": title}), "2026-01-01", "2026-01-01"),
            )
        db.execute("INSERT INTO subscriptions (bangumi_id, title) VALUES (1, '订阅名')")
        db.execute("INSERT INTO subscriptions (bangumi_id, title, enabled) VALUES (2, '暂停', 0)")
        db.execute(
            "INSERT INTO download_tasks (bangumi_id, raw_title, magnet_or_torrent) VALUES (3, 'x', 'magnet:?')"
        )
        db.execute(
            "INSERT INTO download_tasks (bangumi_id, raw_title, magnet_or_torrent) VALUES (4, 'y', 'magnet:?')"
        )
        db.commit()
        db.close()

        assert asyncio.run(resource_warmup.titles_to_warm(app)) == ["葬送的芙莉莲", "最近下载的番"]

        client.portal.call(resource_warmup.warmup_job, app)
        calls_after_warmup = len(queries)
        assert calls_after_warmup == 4  # 两部番 × 两个资源站

        # 详情页的检索参数（两个资源站分开查、各 50 条）命中预检索的缓存，不再访问资源站
        for source in ("mikan", "dmhy"):
            resp = client.get("/api/resources/search", params={"q": "葬送的芙莉莲", "source": source, "limit": 50})
            assert resp.status_code == 200
            assert len(resp.json()["items"]) == 1
        assert len(queries) == calls_after_warmup


def test_warmup_survives_source_errors(tmp_path, monkeypatch):
    import json
    import sqlite3

    from app.services import resource_warmup

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        db = sqlite3.connect(app.state.settings.db_path)
        db.execute(
            "INSERT INTO metadata_cache (cache_key, payload, fetched_at, expires_at) VALUES (?, ?, ?, ?)",
            ("bangumi:subject:v2:1", json.dumps({"title": "葬送的芙莉莲"}), "2026-01-01", "2026-01-01"),
        )
        db.execute("INSERT INTO subscriptions (bangumi_id, title) VALUES (1, '订阅名')")
        db.commit()
        db.close()
        client.portal.call(resource_warmup.warmup_job, app)  # 不抛异常
        assert not getattr(app.state, "resource_search_cache", {})  # 出错的结果不缓存
        assert client.get("/api/health").status_code == 200


def test_resources_search_cache_survives_restart(tmp_path, monkeypatch):
    """检索结果存在数据库里：后端重启后，同一部番直接用存下的结果。"""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text=DMHY_RSS)

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    params = {"q": "芙莉莲", "source": "dmhy", "limit": 50}
    with TestClient(main_module.create_app(Settings(data_dir=tmp_path))) as client:
        first = client.get("/api/resources/search", params=params).json()
    with TestClient(main_module.create_app(Settings(data_dir=tmp_path))) as client:
        again = client.get("/api/resources/search", params=params).json()
    assert calls["n"] == 1
    assert again == first


def test_resources_search_serves_stale_then_refreshes_in_background(tmp_path, monkeypatch):
    """一天内的旧结果先返回（不用等资源站），同时后台更新，下次打开就是新的。"""
    import sqlite3

    rss = {"text": DMHY_RSS}
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text=rss["text"])

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    params = {"q": "芙莉莲", "source": "dmhy", "limit": 50}
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        client.get("/api/resources/search", params=params)
        # 让存下的结果变"旧"：1 小时前查的，已过了新鲜期，但还在一天之内
        db = sqlite3.connect(app.state.settings.db_path)
        db.execute(
            "UPDATE metadata_cache SET fetched_at = datetime('now', '-1 hour') || '+00:00', "
            "expires_at = datetime('now', '-55 minutes') || '+00:00' WHERE cache_key LIKE 'resources:%'"
        )
        db.commit()
        db.close()
        app.state.resource_search_cache.clear()
        rss["text"] = DMHY_RSS.replace("- 28", "- 29")

        stale = client.get("/api/resources/search", params=params).json()
        assert "- 28" in stale["items"][0]["title"]  # 先拿到旧结果

        # 后台更新跑完后，再打开就是新结果
        client.portal.call(_wait_background_refresh, app)
        fresh = client.get("/api/resources/search", params=params).json()
        assert "- 29" in fresh["items"][0]["title"]
        assert calls["n"] == 2


async def _wait_background_refresh(app):
    import asyncio

    tasks = list(getattr(app.state, "resource_refresh_tasks", set()))
    if tasks:
        await asyncio.gather(*tasks)


def test_resources_search_too_old_cache_is_fetched_again(tmp_path, monkeypatch):
    import sqlite3

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text=DMHY_RSS)

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    params = {"q": "芙莉莲", "source": "dmhy", "limit": 50}
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        client.get("/api/resources/search", params=params)
        db = sqlite3.connect(app.state.settings.db_path)
        db.execute(
            "UPDATE metadata_cache SET fetched_at = datetime('now', '-2 days') || '+00:00', "
            "expires_at = datetime('now', '-2 days') || '+00:00' WHERE cache_key LIKE 'resources:%'"
        )
        db.commit()
        db.close()
        app.state.resource_search_cache.clear()
        client.get("/api/resources/search", params=params)
        assert calls["n"] == 2  # 超过一天的旧结果不用，现查
