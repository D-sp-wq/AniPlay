"""番剧搜索与详情接口测试。用 httpx.MockTransport 代替真实 Bangumi 请求。"""

from datetime import timedelta

import httpx
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import Settings
from app.database import connect, init_db
from app.services.cache import write_cache

SEARCH_SAMPLE = {
    "data": [
        {
            "id": 400602,
            "name": "葬送のフリーレン",
            "name_cn": "葬送的芙莉莲",
            "summary": "勇者一行打倒魔王之后的故事。",
            "date": "2023-09-29",
            "images": {
                "common": "http://lain.bgm.tv/pic/cover/c/400602.jpg",
                "large": "http://lain.bgm.tv/pic/cover/l/400602.jpg",
            },
            "rating": {"score": 8.9, "rank": 12},
            "collection": {"doing": 12345},
        }
    ],
    "total": 1,
    "limit": 20,
    "offset": 0,
}

SUBJECT_SAMPLE = {
    "id": 400602,
    "name": "葬送のフリーレン",
    "name_cn": "葬送的芙莉莲",
    "summary": "勇者一行打倒魔王之后的故事 &amp; 新的旅程。",
    "date": "2023-09-29",
    "eps": 28,
    "total_episodes": 28,
    "images": {
        "common": "http://lain.bgm.tv/pic/cover/c/400602.jpg",
        "large": "http://lain.bgm.tv/pic/cover/l/400602.jpg",
    },
    "rating": {"score": 8.9, "rank": 12},
    "collection": {"doing": 12345},
    "tags": [
        {"name": "奇幻", "count": 500},
        {"name": "MADHOUSE", "count": 900},
    ],
}


def _make_client(tmp_path, handler, monkeypatch):
    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    app = main_module.create_app(Settings(data_dir=tmp_path))
    return TestClient(app)


def test_search_anime_success(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v0/search/subjects"
        assert request.url.params["limit"] == "10"
        return httpx.Response(200, json=SEARCH_SAMPLE)

    with _make_client(tmp_path, handler, monkeypatch) as client:
        resp = client.get("/api/anime/search", params={"q": "芙莉莲", "limit": 10})

    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["id"] == 400602
    assert item["title"] == "葬送的芙莉莲"
    assert item["cover"].startswith("https://")
    assert item["score"] == 8.9
    assert item["watching"] == 12345


def test_search_anime_blank_query_returns_422(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("空白关键词不应请求上游")

    with _make_client(tmp_path, handler, monkeypatch) as client:
        assert client.get("/api/anime/search", params={"q": ""}).status_code == 422
        assert client.get("/api/anime/search", params={"q": "   "}).status_code == 422


def test_search_anime_upstream_error_returns_502(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    with _make_client(tmp_path, handler, monkeypatch) as client:
        resp = client.get("/api/anime/search", params={"q": "芙莉莲"})

    assert resp.status_code == 502
    assert "超时" in resp.json()["detail"]


def test_anime_detail_cache_and_refresh(tmp_path, monkeypatch):
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path == "/v0/subjects/400602"
        return httpx.Response(200, json=SUBJECT_SAMPLE)

    with _make_client(tmp_path, handler, monkeypatch) as client:
        r1 = client.get("/api/anime/400602")
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["title"] == "葬送的芙莉莲"
        assert d1["eps"] == 28
        assert d1["summary"] == "勇者一行打倒魔王之后的故事 & 新的旅程。"
        assert [t["name"] for t in d1["tags"]] == ["MADHOUSE", "奇幻"]
        assert d1["stale"] is False

        # 第二次命中缓存，不再请求上游
        r2 = client.get("/api/anime/400602")
        assert r2.status_code == 200
        assert calls == 1

        # 强制刷新会重新请求上游
        r3 = client.get("/api/anime/400602", params={"refresh": "true"})
        assert r3.status_code == 200
        assert calls == 2


def test_anime_detail_not_found_returns_404(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"title": "Not Found"})

    with _make_client(tmp_path, handler, monkeypatch) as client:
        resp = client.get("/api/anime/999999999")

    assert resp.status_code == 404


async def test_anime_detail_stale_fallback(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path)
    await init_db(settings.db_path)
    db = await connect(settings.db_path)
    try:
        from app.services.bangumi import AnimeDetailData

        cached_data = AnimeDetailData(
            id=400602,
            title="葬送的芙莉莲",
            name="葬送のフリーレン",
            name_cn="葬送的芙莉莲",
            summary="旧缓存简介",
            air_date="2023-09-29",
            eps=28,
            total_episodes=28,
            cover=None,
            cover_large=None,
            score=8.9,
            rank=12,
            watching=100,
            tags=[],
            url="https://bgm.tv/subject/400602",
        )
        await write_cache(
            db,
            "bangumi:subject:v2:400602",
            cached_data.model_dump_json(),
            ttl=timedelta(seconds=-10),
        )
    finally:
        await db.close()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    with _make_client(tmp_path, handler, monkeypatch) as client:
        resp = client.get("/api/anime/400602")

    assert resp.status_code == 200
    body = resp.json()
    assert body["stale"] is True
    assert body["summary"] == "旧缓存简介"
