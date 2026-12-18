"""新番日历接口测试。用假的 Bangumi（httpx.MockTransport）代替真实网络请求。"""

import asyncio
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import Settings
from app.database import connect, init_db
from app.services import bangumi
from app.services.bangumi import (
    CALENDAR_CACHE_KEY,
    BangumiError,
    RefreshGuard,
    get_calendar,
    parse_calendar,
)
from app.services.cache import read_cache, utc_now, write_cache

# 按真实 /calendar 返回结构精简的样例，覆盖各种缺字段的情况
SAMPLE = [
    {
        "weekday": {"en": "Mon", "cn": "星期一", "ja": "月耀日", "id": 1},
        "items": [
            {
                "id": 100,
                "url": "http://bgm.tv/subject/100",
                "type": 2,
                "name": "Welsh &amp; Shedar",
                "name_cn": "测试番 A&amp;B",
                "summary": "",
                "air_date": "2026-10-05",
                "air_weekday": 1,
                "rating": {"total": 10, "count": {}, "score": 7.2},
                "rank": 1234,
                "images": {
                    "large": "http://lain.bgm.tv/pic/cover/l/100.jpg",
                    "common": "http://lain.bgm.tv/pic/cover/c/100.jpg",
                },
                "collection": {"doing": 50},
            },
            {  # 没有中文名、没有封面、没有评分、没有收藏数据
                "id": 101,
                "url": "http://bgm.tv/subject/101",
                "type": 2,
                "name": "Only Original Name",
                "name_cn": "",
                "air_date": "",
                "air_weekday": 1,
                "images": None,
            },
            {"name": "缺少 id 的坏数据"},
            {  # 人气更高，应该排在最前
                "id": 102,
                "url": "http://bgm.tv/subject/102",
                "name": "人気作",
                "name_cn": "人气番",
                "air_weekday": 1,
                "rating": {"score": 0},
                "collection": {"doing": 999},
            },
        ],
    },
    {"weekday": {"id": 9}, "items": []},  # 非法星期，应跳过
    "不是字典的坏数据",
    {
        "weekday": {"en": "Sun", "cn": "星期日", "ja": "日耀日", "id": 7},
        "items": [{"id": 700, "name": "日曜", "url": "http://bgm.tv/subject/700"}],
    },
]


def make_app(tmp_path, monkeypatch, handler):
    """创建应用，并让它的共享 HTTP 客户端使用假的 Bangumi。"""
    calls = []

    def recording_handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(recording_handler)),
    )
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    return main_module.create_app(settings), settings, calls


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=SAMPLE)


def timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectTimeout("timed out", request=request)


# ---------- 解析 ----------


def test_parse_calendar_normalizes_items():
    data = parse_calendar(SAMPLE)

    assert [day.weekday for day in data.days] == [1, 2, 3, 4, 5, 6, 7]
    assert data.days[0].name == "星期一"
    monday = data.days[0].items
    assert [item.id for item in monday] == [102, 100, 101]  # 坏数据被跳过，按在看人数排序

    full = monday[1]
    assert full.title == "测试番 A&B"  # HTML 转义已还原
    assert full.name == "Welsh & Shedar"
    # 旧接口的 150 像素小图改成原图按宽度缩放的高清图
    assert full.cover == "https://lain.bgm.tv/r/400/pic/cover/l/100.jpg"
    assert full.cover_large == "https://lain.bgm.tv/r/800/pic/cover/l/100.jpg"
    assert full.url == "https://bgm.tv/subject/100"
    assert (full.score, full.rank, full.watching) == (7.2, 1234, 50)
    assert full.air_date == "2026-10-05"

    bare = monday[2]
    assert bare.title == "Only Original Name"
    assert bare.cover is None and bare.cover_large is None
    assert bare.score is None and bare.rank is None and bare.watching == 0
    assert bare.air_date is None

    assert monday[0].score is None  # 0 分视为暂无评分
    assert data.days[6].items[0].id == 700
    assert all(not day.items for day in data.days[1:6])


@pytest.mark.parametrize("raw", [{}, None, "text", 123])
def test_parse_calendar_rejects_wrong_top_level(raw):
    with pytest.raises(BangumiError):
        parse_calendar(raw)


# ---------- 接口与缓存 ----------


def test_calendar_fetches_then_uses_cache(tmp_path, monkeypatch):
    app, _, calls = make_app(tmp_path, monkeypatch, ok)

    with TestClient(app) as client:
        first = client.get("/api/calendar")
        second = client.get("/api/calendar")

    assert first.status_code == 200
    body = first.json()
    assert len(body["days"]) == 7
    assert body["stale"] is False
    assert body["days"][0]["items"][0]["id"] == 102
    assert str(calls[0].url) == bangumi.CALENDAR_URL
    assert second.json() == body
    assert len(calls) == 1  # 第二次命中缓存，没有再请求 Bangumi


def test_calendar_refetches_after_expiry(tmp_path, monkeypatch):
    app, settings, calls = make_app(tmp_path, monkeypatch, ok)

    with TestClient(app) as client:
        client.get("/api/calendar")
        expire_cache(client, settings)
        response = client.get("/api/calendar")

    assert response.status_code == 200
    assert response.json()["stale"] is False
    assert len(calls) == 2


def test_refresh_param_bypasses_fresh_cache(tmp_path, monkeypatch):
    app, settings, calls = make_app(tmp_path, monkeypatch, ok)

    with TestClient(app) as client:
        client.get("/api/calendar")
        # 把缓存的获取时间改到 1 分钟前，超出「10 秒内不重复刷新」的保护
        client.portal.call(rewrite_cache, settings, timedelta(minutes=-1), timedelta(hours=6))
        client.get("/api/calendar", params={"refresh": "true"})
        client.get("/api/calendar", params={"refresh": "true"})  # 紧接着再点一次

    assert len(calls) == 2  # 第二次强制刷新在 10 秒保护内，复用了刚才的结果


def test_calendar_returns_stale_cache_when_bangumi_fails(tmp_path, monkeypatch):
    responses = [httpx.Response(200, json=SAMPLE), httpx.Response(503)]
    app, settings, calls = make_app(tmp_path, monkeypatch, lambda req: responses.pop(0))

    with TestClient(app) as client:
        fresh = client.get("/api/calendar").json()
        expire_cache(client, settings)
        response = client.get("/api/calendar")

    assert response.status_code == 200
    body = response.json()
    assert body["stale"] is True
    assert body["days"] == fresh["days"]
    # 返回的是旧缓存的获取时间（expire_cache 把它改到了 7 小时前）
    assert body["fetched_at"] < fresh["fetched_at"]


@pytest.mark.parametrize(
    ("handler", "message"),
    [
        (lambda req: httpx.Response(500), "状态码 500"),
        (lambda req: httpx.Response(200, text="<html>维护中</html>"), "JSON"),
        (lambda req: httpx.Response(200, json={"error": "x"}), "格式不正确"),
        (timeout, "超时"),
    ],
)
def test_calendar_without_cache_reports_error(tmp_path, monkeypatch, handler, message):
    app, _, _ = make_app(tmp_path, monkeypatch, handler)

    with TestClient(app) as client:
        response = client.get("/api/calendar")

    assert response.status_code == 502
    assert message in response.json()["detail"]


def test_connection_error_is_reported(tmp_path, monkeypatch):
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    app, _, _ = make_app(tmp_path, monkeypatch, refuse)
    with TestClient(app) as client:
        response = client.get("/api/calendar")

    assert response.status_code == 502
    assert "无法连接 Bangumi" in response.json()["detail"]


def test_corrupt_cache_is_ignored(tmp_path, monkeypatch):
    app, settings, calls = make_app(tmp_path, monkeypatch, ok)

    with TestClient(app) as client:
        client.portal.call(store_raw_cache, settings, "{not json")
        response = client.get("/api/calendar")

    assert response.status_code == 200
    assert len(calls) == 1


# ---------- 同时到来的多个请求 ----------


async def run_concurrently(tmp_path, handler, count=5, guard=None):
    """模拟 count 个请求同时获取放送表，返回各自的结果（或异常）。"""
    db_path = tmp_path / "c.db"
    await init_db(db_path)
    guard = guard or RefreshGuard()
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def one():
        db = await connect(db_path)
        try:
            return await get_calendar(db, client, guard)
        finally:
            await db.close()

    try:
        return await asyncio.gather(*(one() for _ in range(count)), return_exceptions=True)
    finally:
        await client.aclose()


async def test_concurrent_requests_fetch_only_once(tmp_path):
    calls = 0

    async def slow_ok(request):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return httpx.Response(200, json=SAMPLE)

    results = await run_concurrently(tmp_path, slow_ok)

    assert calls == 1
    assert all(not isinstance(r, Exception) and r.days[0].items for r in results)


async def test_outage_does_not_make_requests_wait_in_line(tmp_path):
    calls = 0

    async def slow_timeout(request):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        raise httpx.ConnectTimeout("timed out", request=request)

    results = await run_concurrently(tmp_path, slow_timeout)

    # 只真正尝试一次；排队的请求直接拿到同样的错误，而不是各自再等一次超时
    assert calls == 1
    assert all(isinstance(r, BangumiError) and "超时" in str(r) for r in results)


async def test_recent_failure_skips_retry_and_returns_stale(tmp_path):
    db_path = tmp_path / "s.db"
    await init_db(db_path)
    db = await connect(db_path)
    calls = 0

    def fail(request):
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    client = httpx.AsyncClient(transport=httpx.MockTransport(fail))
    guard = RefreshGuard()
    try:
        await write_cache(
            db,
            CALENDAR_CACHE_KEY,
            parse_calendar(SAMPLE).model_dump_json(),
            timedelta(hours=6),
            now=utc_now() - timedelta(hours=7),
        )
        first = await get_calendar(db, client, guard)
        second = await get_calendar(db, client, guard)  # 5 分钟冷却期内
        forced = await get_calendar(db, client, guard, force_refresh=True)
    finally:
        await client.aclose()
        await db.close()

    assert first.stale and second.stale and forced.stale
    assert calls == 2  # 第二次没有重试；点「刷新」的那次仍然会重试


# ---------- 缓存工具函数 ----------


async def test_cache_round_trip_and_overwrite(tmp_path):
    db_path = tmp_path / "t.db"
    await init_db(db_path)
    db = await connect(db_path)
    try:
        assert await read_cache(db, "k") is None
        now = utc_now()
        await write_cache(db, "k", "v1", timedelta(hours=1), now=now)
        await write_cache(db, "k", "v2", timedelta(hours=1), now=now)
        entry = await read_cache(db, "k")
        assert entry.payload == "v2"
        assert entry.fetched_at == now
        assert entry.is_fresh(now + timedelta(minutes=59))
        assert not entry.is_fresh(now + timedelta(hours=1))
    finally:
        await db.close()


# ---------- 辅助函数 ----------


async def rewrite_cache(settings, fetched_offset, ttl):
    """把缓存的获取时间改成「现在 + fetched_offset」，有效期 ttl。"""
    db = await connect(settings.db_path)
    try:
        entry = await read_cache(db, CALENDAR_CACHE_KEY)
        await write_cache(db, CALENDAR_CACHE_KEY, entry.payload, ttl, now=utc_now() + fetched_offset)
    finally:
        await db.close()


def expire_cache(client, settings):
    client.portal.call(rewrite_cache, settings, timedelta(hours=-7), timedelta(hours=6))


async def store_raw_cache(settings, payload):
    db = await connect(settings.db_path)
    try:
        await write_cache(db, CALENDAR_CACHE_KEY, payload, timedelta(hours=6))
    finally:
        await db.close()


def test_cover_urls_handles_v0_and_unknown_hosts() -> None:
    from app.services.bangumi import _cover_urls

    # v0 接口已经带 /r/<宽度>，统一换成我们要的宽度
    assert _cover_urls("https://lain.bgm.tv/r/200/pic/cover/l/13/c5/1_a.jpg") == (
        "https://lain.bgm.tv/r/400/pic/cover/l/13/c5/1_a.jpg",
        "https://lain.bgm.tv/r/800/pic/cover/l/13/c5/1_a.jpg",
    )
    # 认不出的地址原样使用：第一个当卡片图，最后一个当大图
    assert _cover_urls("http://example.com/s.jpg", None, "http://example.com/l.jpg") == (
        "https://example.com/s.jpg",
        "https://example.com/l.jpg",
    )
    assert _cover_urls(None, "") == (None, None)
