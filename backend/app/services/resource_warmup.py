"""资源检索的缓存 + 后台预检索。

详情页最慢的一步是资源检索：手机要去资源站拉 RSS，Mikan 常要 5～15 秒。
- 缓存存在数据库里（metadata_cache 表），手机重启也不丢：
  - 几分钟内查过的：直接返回。
  - 一天内查过、但已经有点旧的：先把旧结果返回给页面（秒开），同时在后台重新查一次，下次打开就是新的。
  - 超过一天或没查过：现查。
- 预检索：定时把"我的库"里最常打开的番（开启中的订阅、最近下载过的番）先查好放进缓存，
  打开详情页时基本不用等。

缓存只给详情页的检索接口用；自动追番的定时检查不经过这里，永远查最新的。
"""

import asyncio
import json
import logging
import time
from datetime import timedelta

import httpx
from fastapi import FastAPI

from app.database import connect
from app.services.cache import read_cache, utc_now, write_cache
from app.services.sources import ResourceSearchResponse, search_resources
from app.services.subject_matching import wide_keyword

logger = logging.getLogger("aniplay.warmup")

SEARCH_CACHE_SECONDS = 5 * 60  # 详情页自己查到的结果，5 分钟内算"新的"
WARM_CACHE_SECONDS = 40 * 60  # 预检索的结果 40 分钟内算"新的"（比预检索间隔 30 分钟长一点）
STALE_SERVE_SECONDS = 24 * 60 * 60  # 一天内的旧结果可以先顶上，同时后台更新
MEMORY_CACHE_MAX_ENTRIES = 64
STORE_KEY_PREFIX = "resources:v1"

# 预检索要和详情页的请求参数一致，才能命中同一条缓存（前端：Mikan 和动漫花园分开查，各最多 50 条）
WARM_SOURCES = ("dmhy", "mikan")
WARM_LIMIT = 50
DEEP_LIMIT = 500  # 要往更早的资源里找时，一次最多取多少条
WARM_MAX_TITLES = 15  # 每轮最多预检索几部番，避免给资源站和手机太大压力
WARM_RECENT_DAYS = 30  # "最近下载过"指 30 天内
WARM_GAP_SECONDS = 2.0  # 两次检索之间歇一下，对资源站礼貌一点

CacheKey = tuple[str, str, int]


def _memory(app: FastAPI) -> dict[CacheKey, tuple[float, ResourceSearchResponse]]:
    """内存里的一层：几分钟内的新结果，省得每次都读数据库、解析 JSON。"""
    cache = getattr(app.state, "resource_search_cache", None)
    if cache is None:
        cache = {}
        app.state.resource_search_cache = cache
    return cache


def _remember(app: FastAPI, key: CacheKey, fresh_until: float, result: ResourceSearchResponse) -> None:
    cache = _memory(app)
    cache.pop(key, None)  # 重新放到最后，表示最新
    cache[key] = (fresh_until, result)
    while len(cache) > MEMORY_CACHE_MAX_ENTRIES:
        cache.pop(next(iter(cache)))  # 字典按放入顺序排列，最早的在前


def _store_key(key: CacheKey) -> str:
    keyword, source, limit = key
    return f"{STORE_KEY_PREFIX}:{source}:{limit}:{keyword}"


async def _fetch_and_store(
    app: FastAPI, client: httpx.AsyncClient, key: CacheKey, ttl_seconds: float
) -> ResourceSearchResponse:
    keyword, source, limit = key
    result = await search_resources(client, keyword=keyword, source=source, limit=limit)
    # 有站点出错（warnings 非空）时不缓存，下次再试
    if not result.warnings:
        _remember(app, key, time.monotonic() + ttl_seconds, result)
        db = await connect(app.state.settings.db_path)
        try:
            await write_cache(db, _store_key(key), result.model_dump_json(), timedelta(seconds=ttl_seconds))
        finally:
            await db.close()
    return result


def _refresh_in_background(app: FastAPI, client: httpx.AsyncClient, key: CacheKey, ttl_seconds: float) -> None:
    """后台重新查一次；同一个关键词同时只查一次，出错只记日志。"""
    running: set[CacheKey] | None = getattr(app.state, "resource_refreshing", None)
    if running is None:
        running = app.state.resource_refreshing = set()
    if key in running:
        return
    running.add(key)

    async def refresh() -> None:
        try:
            await _fetch_and_store(app, client, key, ttl_seconds)
        except Exception:  # noqa: BLE001 — 后台更新失败不影响页面，旧结果继续用
            logger.warning("后台更新资源检索 %s 出错", key[0], exc_info=True)
        finally:
            running.discard(key)

    task = asyncio.get_running_loop().create_task(refresh())
    # 留住任务的引用，免得还没跑完就被回收
    tasks: set[asyncio.Task] | None = getattr(app.state, "resource_refresh_tasks", None)
    if tasks is None:
        tasks = app.state.resource_refresh_tasks = set()
    tasks.add(task)
    task.add_done_callback(tasks.discard)


async def cached_search(
    app: FastAPI,
    client: httpx.AsyncClient,
    *,
    keyword: str,
    source: str,
    limit: int,
    refresh: bool = False,
    ttl_seconds: float = SEARCH_CACHE_SECONDS,
) -> ResourceSearchResponse:
    """先查缓存；一天内的旧结果先返回并在后台更新；没有（或 refresh）再去资源站查。"""
    key = (keyword, source, limit)
    if not refresh:
        hit = _memory(app).get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]

        db = await connect(app.state.settings.db_path)
        try:
            entry = await read_cache(db, _store_key(key))
        finally:
            await db.close()
        if entry is not None:
            age = (utc_now() - entry.fetched_at).total_seconds()
            try:
                stored = ResourceSearchResponse.model_validate_json(entry.payload)
            except ValueError:
                stored = None
            if stored is not None and entry.is_fresh():
                left = (entry.expires_at - utc_now()).total_seconds()
                _remember(app, key, time.monotonic() + left, stored)
                return stored
            if stored is not None and 0 <= age < STALE_SERVE_SECONDS:
                _refresh_in_background(app, client, key, ttl_seconds)
                return stored

    return await _fetch_and_store(app, client, key, ttl_seconds)


async def titles_to_warm(app: FastAPI) -> list[str]:
    """挑出要预检索的番名：开启中的订阅在前，其次是最近 30 天下载过的番。

    番名用详情页显示的那个标题（Bangumi 详情缓存里的 title），这样和详情页检索的关键词一致。
    没打开过详情页（没有缓存）的番跳过。
    """
    db = await connect(app.state.settings.db_path)
    try:
        async with db.execute(
            "SELECT bangumi_id FROM subscriptions WHERE enabled = 1 ORDER BY created_at DESC"
        ) as cur:
            ids = [row["bangumi_id"] for row in await cur.fetchall()]
        async with db.execute(
            """
            SELECT bangumi_id, MAX(created_at) AS last_at FROM download_tasks
            WHERE bangumi_id IS NOT NULL AND created_at >= datetime('now', ?)
            GROUP BY bangumi_id ORDER BY last_at DESC
            """,
            (f"-{WARM_RECENT_DAYS} days",),
        ) as cur:
            ids += [row["bangumi_id"] for row in await cur.fetchall()]

        titles: list[str] = []
        seen_ids: set[int] = set()
        for bangumi_id in ids:
            if bangumi_id in seen_ids or len(titles) >= WARM_MAX_TITLES:
                continue
            seen_ids.add(bangumi_id)
            async with db.execute(
                "SELECT payload FROM metadata_cache WHERE cache_key = ?",
                (f"bangumi:subject:v2:{bangumi_id}",),
            ) as cur:
                row = await cur.fetchone()
            if row is None:
                continue
            try:
                payload = json.loads(row["payload"])
            except (TypeError, ValueError):
                continue
            title = str(payload.get("title") or payload.get("name") or "").strip()
            if title and title not in titles:
                titles.append(title)
        return titles
    finally:
        await db.close()


async def warmup_job(app: FastAPI) -> None:
    """定时任务：把常看的番的资源先查好。任何一步出错都只记日志，不影响别的。"""
    try:
        titles = await titles_to_warm(app)
    except Exception:  # noqa: BLE001
        logger.exception("预检索：读取番剧列表出错")
        return
    client = app.state.http_client
    warmed = 0
    keywords = [(title, WARM_LIMIT) for title in titles]
    # 详情页会用去掉“第二赛段”之类后缀的片名多搜一次，也先查好
    keywords += [(wide, DEEP_LIMIT) for wide in dict.fromkeys(map(wide_keyword, titles)) if wide]
    jobs = [(keyword, limit, source) for keyword, limit in keywords for source in WARM_SOURCES]
    for index, (keyword, limit, source) in enumerate(jobs):
        if index:
            await asyncio.sleep(WARM_GAP_SECONDS)
        try:
            result = await cached_search(
                app,
                client,
                keyword=keyword,
                source=source,
                limit=limit,
                refresh=True,
                ttl_seconds=WARM_CACHE_SECONDS,
            )
            if not result.warnings:
                warmed += 1
        except Exception:  # noqa: BLE001 — 单部番出错不影响其他番
            logger.warning("预检索 %s（%s）出错", keyword, source, exc_info=True)
    if titles:
        logger.info("预检索完成：%d 部番，%d / %d 次检索成功", len(titles), warmed, len(jobs))
