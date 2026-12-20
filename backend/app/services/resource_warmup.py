"""资源检索的短时缓存 + 后台预检索。

详情页最慢的一步是资源检索：手机要去资源站拉 RSS，常要 3～5 秒。
- 短时缓存：同一部番几分钟内再打开详情页时直接返回结果。
- 预检索：定时把"我的库"里最常打开的番（开启中的订阅、最近下载过的番）先查好放进缓存，
  打开详情页时基本不用等。

缓存只在内存里，只给详情页的检索接口用；自动追番的定时检查不经过这里，永远查最新的。
"""

import asyncio
import json
import logging
import time

import httpx
from fastapi import FastAPI

from app.database import connect
from app.services.sources import ResourceSearchResponse, search_resources

logger = logging.getLogger("aniplay.warmup")

SEARCH_CACHE_SECONDS = 5 * 60  # 详情页自己查到的结果记 5 分钟
WARM_CACHE_SECONDS = 40 * 60  # 预检索的结果记 40 分钟（比预检索间隔 30 分钟长一点，中间不断档）
SEARCH_CACHE_MAX_ENTRIES = 64

# 预检索要和详情页的请求参数一致，才能命中同一条缓存（前端：全部资源站、最多 100 条）
WARM_SOURCE = "all"
WARM_LIMIT = 100
WARM_MAX_TITLES = 15  # 每轮最多预检索几部番，避免给资源站和手机太大压力
WARM_RECENT_DAYS = 30  # "最近下载过"指 30 天内
WARM_GAP_SECONDS = 2.0  # 两次检索之间歇一下，对资源站礼貌一点

CacheKey = tuple[str, str, int]


def _cache(app: FastAPI) -> dict[CacheKey, tuple[float, ResourceSearchResponse]]:
    cache = getattr(app.state, "resource_search_cache", None)
    if cache is None:
        cache = {}
        app.state.resource_search_cache = cache
    return cache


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
    """先查短时缓存，没有（或 refresh）再去资源站查，并把成功的结果放进缓存。"""
    cache = _cache(app)
    key = (keyword, source, limit)
    now = time.monotonic()
    hit = cache.get(key)
    if hit and not refresh and hit[0] > now:
        return hit[1]

    result = await search_resources(client, keyword=keyword, source=source, limit=limit)
    # 有站点出错（warnings 非空）时不缓存，下次再试
    if not result.warnings:
        cache.pop(key, None)  # 重新放到最后，表示最新
        cache[key] = (now + ttl_seconds, result)
        while len(cache) > SEARCH_CACHE_MAX_ENTRIES:
            cache.pop(next(iter(cache)))  # 字典按放入顺序排列，最早的在前
    return result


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
    for index, title in enumerate(titles):
        if index:
            await asyncio.sleep(WARM_GAP_SECONDS)
        try:
            result = await cached_search(
                app,
                client,
                keyword=title,
                source=WARM_SOURCE,
                limit=WARM_LIMIT,
                refresh=True,
                ttl_seconds=WARM_CACHE_SECONDS,
            )
            if not result.warnings:
                warmed += 1
        except Exception:  # noqa: BLE001 — 单部番出错不影响其他番
            logger.warning("预检索 %s 出错", title, exc_info=True)
    if titles:
        logger.info("预检索完成：%d / %d 部番的资源已准备好", warmed, len(titles))
