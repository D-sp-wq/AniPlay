"""往季番剧：按「年份 + 1/4/7/10 月」列出那一季开播的动画（数据来自 Bangumi 搜索接口）。

以前的季度几乎不再变化，结果会在 metadata_cache 里存较长时间；
Bangumi 连不上时，有旧缓存就先返回旧的（stale=True），没有才报错。
"""

import logging
from datetime import date, datetime, timedelta
from enum import IntEnum
from typing import Literal

import aiosqlite
import httpx
from pydantic import ValidationError

from app.services.bangumi import BangumiError, SearchResponse, post_search
from app.services.cache import read_cache, utc_now, write_cache

logger = logging.getLogger(__name__)

SeasonSort = Literal["heat", "score"]
SeasonKind = Literal["all", "tv", "web", "movie"]

PAGE_SIZE = 20  # Bangumi 搜索接口每页最多给 20 条
# 上一季最后一个月 20 号以后开播的，多半是提前开播的下一季新番，归到下一季
EARLY_START_DAY = 20
# 按日期范围搜索比普通搜索慢（实测偶尔超过 10 秒），多等一会儿；要小于前端的 30 秒
SEASON_TIMEOUT = 25.0
RECENT_TTL = timedelta(days=1)
OLD_TTL = timedelta(days=7)

_KIND_TAGS = {"tv": "TV", "web": "WEB", "movie": "剧场版"}


class SeasonMonth(IntEnum):
    """季度的第一个月。用枚举而不是 Literal：网址参数是文字，枚举才会自动转成数字。"""

    WINTER = 1
    SPRING = 4
    SUMMER = 7
    AUTUMN = 10


class SeasonResponse(SearchResponse):
    fetched_at: datetime
    stale: bool = False


def season_range(year: int, month: int) -> tuple[date, date]:
    """这一季的开播日期范围：[开始, 结束)。例如 2024 年 7 月季是 2024-06-20 到 2024-09-20。"""
    start = date(year - 1, 12, EARLY_START_DAY) if month == 1 else date(year, month - 1, EARLY_START_DAY)
    return start, date(year, month + 2, EARLY_START_DAY)


async def get_season(
    db: aiosqlite.Connection,
    client: httpx.AsyncClient,
    year: int,
    month: SeasonMonth,
    sort: SeasonSort = "heat",
    kind: SeasonKind = "all",
    offset: int = 0,
    force_refresh: bool = False,
) -> SeasonResponse:
    """取某一季的一页番剧：优先用没过期的缓存，否则请求 Bangumi。"""
    cache_key = f"bangumi:season:v1:{year}-{month:02d}:{kind}:{sort}:{offset}"
    cached: SearchResponse | None = None
    entry = await read_cache(db, cache_key)
    if entry is not None:
        try:
            cached = SearchResponse.model_validate_json(entry.payload)
        except ValidationError:
            logger.warning("往季番剧缓存已损坏（%s），将重新获取", cache_key)
    if cached and entry.is_fresh() and not force_refresh:
        return SeasonResponse(**cached.model_dump(), fetched_at=entry.fetched_at)

    start, end = season_range(year, month)
    filters: dict = {"type": [2], "air_date": [f">={start}", f"<{end}"]}
    if kind != "all":
        filters["meta_tags"] = [_KIND_TAGS[kind]]
    try:
        data = await post_search(
            client,
            {"keyword": "", "sort": sort, "filter": filters},
            limit=PAGE_SIZE,
            offset=offset,
            timeout=SEASON_TIMEOUT,
        )
    except BangumiError as exc:
        if cached is None:
            raise
        logger.warning("刷新往季番剧失败，先返回旧缓存（%s）：%s", cache_key, exc)
        return SeasonResponse(**cached.model_dump(), fetched_at=entry.fetched_at, stale=True)

    ttl = OLD_TTL if utc_now().date() - end > timedelta(days=365) else RECENT_TTL
    entry = await write_cache(db, cache_key, data.model_dump_json(), ttl)
    return SeasonResponse(**data.model_dump(), fetched_at=entry.fetched_at)
