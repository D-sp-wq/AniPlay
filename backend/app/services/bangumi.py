"""Bangumi.tv（bgm.tv）开放 API 的封装。

目前只用到「每日放送」接口：GET https://api.bgm.tv/calendar
它返回本季正在播出的番剧，按星期一到星期日分成 7 组。
接口文档：https://bangumi.github.io/api/

流程：
1. 先查本地缓存（metadata_cache 表），没过期就直接用；
2. 过期了再请求 Bangumi，把结果整理成我们自己的格式后存进缓存；
3. 请求失败时，如果有旧缓存就先返回旧数据（stale=True），没有才报错。
"""

import asyncio
import html
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import aiosqlite
import httpx
from pydantic import BaseModel, ValidationError

from app.services.cache import read_cache, utc_now, write_cache

logger = logging.getLogger(__name__)

CALENDAR_URL = "https://api.bgm.tv/calendar"
SEARCH_URL = "https://api.bgm.tv/v0/search/subjects"
SUBJECT_URL_TEMPLATE = "https://api.bgm.tv/v0/subjects/{subject_id}"
# 键名带版本号：缓存里的数据格式变了（如封面改成高清地址）就加一，旧缓存自然作废
CALENDAR_CACHE_KEY = "bangumi:calendar:v2"
# 放送表一天内变化很少，6 小时刷新一次足够，也避免频繁请求 Bangumi
CALENDAR_CACHE_TTL = timedelta(hours=6)
SUBJECT_CACHE_TTL = timedelta(hours=6)
# 刷新失败后，这段时间内普通请求直接返回旧缓存，不再重试（点「刷新」仍会重试）
FAILURE_COOLDOWN = timedelta(minutes=5)

WEEKDAY_NAMES = {
    1: "星期一",
    2: "星期二",
    3: "星期三",
    4: "星期四",
    5: "星期五",
    6: "星期六",
    7: "星期日",
}


class BangumiError(Exception):
    """请求或解析 Bangumi 数据失败。message 是给用户看的中文说明。"""


class BangumiNotFoundError(BangumiError):
    """Bangumi 上找不到对应的番剧条目。"""


# ---------- 对外返回的数据结构（前端直接使用） ----------


class CalendarItem(BaseModel):
    id: int  # Bangumi 条目 ID
    title: str  # 显示用标题：有中文名用中文名，否则用原名
    name: str  # 原名（通常是日文）
    name_cn: str  # 中文名，可能为空字符串
    air_date: str | None  # 首播日期，如 "2026-10-05"
    weekday: int  # 1～7，表示星期一～星期日
    cover: str | None  # 封面图（中等尺寸）
    cover_large: str | None  # 封面图（大图）
    score: float | None  # Bangumi 评分（0～10），评分人数太少时可能没有
    rank: int | None  # Bangumi 排名
    watching: int  # Bangumi 上「在看」的人数
    url: str  # Bangumi 条目页面


class CalendarDay(BaseModel):
    weekday: int
    name: str
    items: list[CalendarItem]


class CalendarResponse(BaseModel):
    days: list[CalendarDay]  # 固定 7 天，星期一在前
    fetched_at: datetime  # 这份数据从 Bangumi 获取的时间（UTC）
    stale: bool = False  # True 表示刚才刷新失败，返回的是旧缓存


class CalendarData(BaseModel):
    """存进缓存的内容（不含 fetched_at / stale，它们由缓存记录决定）。"""

    days: list[CalendarDay]


class AnimeSummary(BaseModel):
    id: int
    title: str
    name: str
    name_cn: str
    air_date: str | None
    cover: str | None
    cover_large: str | None
    score: float | None
    rank: int | None
    watching: int
    collected: int = 0  # Bangumi 上「看过」的人数
    summary: str
    url: str


class SearchResponse(BaseModel):
    items: list[AnimeSummary]
    total: int
    limit: int
    offset: int


class AnimeTag(BaseModel):
    name: str
    count: int


class AnimeDetailData(BaseModel):
    """存进缓存的番剧详情内容（不含 fetched_at / stale）。"""

    id: int
    title: str
    name: str
    name_cn: str
    summary: str
    air_date: str | None
    eps: int | None
    total_episodes: int | None
    cover: str | None
    cover_large: str | None
    score: float | None
    rank: int | None
    watching: int
    tags: list[AnimeTag]
    url: str


class AnimeDetail(AnimeDetailData):
    fetched_at: datetime
    stale: bool = False


# ---------- 解析 Bangumi 原始数据 ----------


def _https(url: Any) -> str | None:
    """Bangumi 返回的图片和页面地址是 http://，统一换成 https://，
    避免以后通过 https 访问 AniPlay 时浏览器拦截不安全的图片。"""
    if not isinstance(url, str) or not url:
        return None
    if url.startswith("http://"):
        return "https://" + url[len("http://") :]
    return url


# Bangumi 的封面地址形如 https://lain.bgm.tv/pic/cover/<尺寸字母>/<路径>，
# 前面加 /r/<宽度> 可以让图床按指定宽度缩放原图（新接口 v0 本身就这样返回）。
_BGM_COVER_RE = re.compile(r"^(https://lain\.bgm\.tv)(?:/r/\d+)?/pic/cover/[a-z]/(.+)$")
CARD_COVER_WIDTH = 400  # 卡片用：高清屏上也清楚，一张约 50 KB
LARGE_COVER_WIDTH = 800  # 详情页大图：比原图（约 200 KB）小，肉眼看不出差别


def _cover_urls(*candidates: Any) -> tuple[str | None, str | None]:
    """从 Bangumi 给的几种封面地址里，得到（卡片图，大图）两种清晰度。

    旧的放送表接口只给 150 像素左右的小图（/pic/cover/c/），放大后很糊，
    所以统一改用原图按宽度缩放。认不出的地址原样使用。"""
    urls = [u for u in (_https(c) for c in candidates) if u]
    if not urls:
        return None, None
    for url in urls:
        match = _BGM_COVER_RE.match(url)
        if match:
            host, path = match.groups()
            return (
                f"{host}/r/{CARD_COVER_WIDTH}/pic/cover/l/{path}",
                f"{host}/r/{LARGE_COVER_WIDTH}/pic/cover/l/{path}",
            )
    return urls[0], urls[-1]


def _parse_item(raw: dict[str, Any], weekday: int) -> CalendarItem:
    images = raw.get("images") or {}
    rating = raw.get("rating") or {}
    collection = raw.get("collection") or {}
    cover, cover_large = _cover_urls(images.get("common"), images.get("medium"), images.get("large"))
    # Bangumi 返回的名字带 HTML 转义（例如 & 写成 &amp;amp;），还原成普通文字
    name = html.unescape(str(raw.get("name") or ""))
    name_cn = html.unescape(str(raw.get("name_cn") or ""))
    subject_id = int(raw["id"])
    score = rating.get("score")
    return CalendarItem(
        id=subject_id,
        title=name_cn or name,
        name=name,
        name_cn=name_cn,
        air_date=raw.get("air_date") or None,
        weekday=weekday,
        cover=cover,
        cover_large=cover_large,
        score=score if score else None,  # 0 分表示还没人评分
        rank=raw.get("rank") or None,
        watching=int(collection.get("doing") or 0),
        url=_https(raw.get("url")) or f"https://bgm.tv/subject/{subject_id}",
    )


def parse_calendar(raw: Any) -> CalendarData:
    """把 /calendar 的原始 JSON 整理成 7 天的列表。

    单个番剧数据有问题只跳过它本身，不影响其他番剧；
    整体格式不对（不是列表）才报错。
    """
    if not isinstance(raw, list):
        raise BangumiError("Bangumi 返回的放送表格式不正确")

    items_by_day: dict[int, list[CalendarItem]] = {day: [] for day in WEEKDAY_NAMES}
    for day in raw:
        try:
            weekday = int(day["weekday"]["id"])
            raw_items = day["items"]
        except (KeyError, TypeError, ValueError):
            logger.warning("跳过格式异常的放送日：%r", str(day)[:200])
            continue
        if weekday not in items_by_day or not isinstance(raw_items, list):
            logger.warning("跳过格式异常的放送日：%r", str(day)[:200])
            continue
        for raw_item in raw_items:
            try:
                items_by_day[weekday].append(_parse_item(raw_item, weekday))
            except (KeyError, TypeError, ValueError, AttributeError, ValidationError):
                logger.warning("跳过格式异常的番剧：%r", str(raw_item)[:200])

    days = []
    for weekday, items in items_by_day.items():
        # 在看人数多的排前面，前端不用再排序
        items.sort(key=lambda item: item.watching, reverse=True)
        days.append(CalendarDay(weekday=weekday, name=WEEKDAY_NAMES[weekday], items=items))
    return CalendarData(days=days)


async def fetch_calendar(client: httpx.AsyncClient) -> CalendarData:
    """向 Bangumi 请求最新放送表。所有网络和格式错误都转换成 BangumiError。"""
    try:
        response = await client.get(CALENDAR_URL)
        response.raise_for_status()
        raw = response.json()
    except httpx.TimeoutException as exc:
        raise BangumiError("连接 Bangumi 超时，请检查网络或代理设置（ANIPLAY_PROXY）") from exc
    except httpx.HTTPStatusError as exc:
        raise BangumiError(
            f"Bangumi 返回错误状态码 {exc.response.status_code}，请稍后再试"
        ) from exc
    except httpx.HTTPError as exc:
        raise BangumiError(
            f"无法连接 Bangumi：{exc.__class__.__name__}，请检查网络或代理设置（ANIPLAY_PROXY）"
        ) from exc
    except ValueError as exc:  # JSON 解析失败
        raise BangumiError("Bangumi 返回的内容不是有效的 JSON") from exc
    return parse_calendar(raw)


# ---------- 带缓存的对外入口 ----------


async def _read_cached_calendar(
    db: aiosqlite.Connection,
) -> tuple[CalendarData, datetime, bool] | None:
    """返回 (数据, 获取时间, 是否未过期)；没有缓存或缓存损坏时返回 None。"""
    entry = await read_cache(db, CALENDAR_CACHE_KEY)
    if entry is None:
        return None
    try:
        data = CalendarData.model_validate_json(entry.payload)
    except ValidationError:
        logger.warning("放送表缓存已损坏，将重新获取")
        return None
    return data, entry.fetched_at, entry.is_fresh()


@dataclass
class RefreshGuard:
    """防止重复请求 Bangumi 的「门卫」，整个服务共用一个（见 main.py）。

    - lock：同一时间只让一个请求去 Bangumi 刷新，其他请求排队等它的结果；
    - last_failure_at：最近一次刷新失败的时间。Bangumi 连不上时，
      短时间内不再反复重试，直接返回旧缓存，避免每个请求都等满超时。
    """

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_failure_at: datetime | None = None
    last_error: str = ""

    def failed_since(self, moment: datetime) -> bool:
        return self.last_failure_at is not None and self.last_failure_at >= moment


async def get_calendar(
    db: aiosqlite.Connection,
    client: httpx.AsyncClient,
    guard: RefreshGuard,
    force_refresh: bool = False,
) -> CalendarResponse:
    """获取放送表：优先用未过期的缓存，否则请求 Bangumi。"""
    started = utc_now()
    cached = await _read_cached_calendar(db)
    if cached and not force_refresh:
        data, fetched_at, fresh = cached
        if fresh:
            return CalendarResponse(days=data.days, fetched_at=fetched_at)
        if guard.failed_since(started - FAILURE_COOLDOWN):
            # 刚刚才刷新失败过，先不重试，直接给旧数据
            return CalendarResponse(days=data.days, fetched_at=fetched_at, stale=True)

    async with guard.lock:
        # 等锁期间，别的请求可能已经刷新成功或失败了，再检查一次
        cached = await _read_cached_calendar(db)
        if cached and cached[2] and (not force_refresh or cached[1] > _recent()):
            return CalendarResponse(days=cached[0].days, fetched_at=cached[1])
        if guard.failed_since(started):
            # 排队期间前一个请求已经失败，没必要再等一次超时
            if cached is None:
                raise BangumiError(guard.last_error)
            return CalendarResponse(days=cached[0].days, fetched_at=cached[1], stale=True)

        try:
            data = await fetch_calendar(client)
        except BangumiError as exc:
            guard.last_failure_at = utc_now()
            guard.last_error = str(exc)
            if cached is None:
                raise
            logger.warning("刷新放送表失败，先返回旧缓存：%s", exc)
            return CalendarResponse(days=cached[0].days, fetched_at=cached[1], stale=True)

        guard.last_failure_at = None
        entry = await write_cache(
            db, CALENDAR_CACHE_KEY, data.model_dump_json(), CALENDAR_CACHE_TTL
        )
        return CalendarResponse(days=data.days, fetched_at=entry.fetched_at)


def _recent() -> datetime:
    """强制刷新时，10 秒内刚刷新过的结果直接复用，避免连点刷新按钮重复请求。"""
    return utc_now() - timedelta(seconds=10)


# ---------- 搜索与番剧详情 ----------


def _extract_subject_common(raw: dict[str, Any]) -> dict[str, Any]:
    """从 Bangumi v0 subject 对象提取公共字段（兼容 search 与 detail 返回）。"""
    images = raw.get("images") if isinstance(raw.get("images"), dict) else {}
    rating = raw.get("rating") if isinstance(raw.get("rating"), dict) else {}
    collection = raw.get("collection") if isinstance(raw.get("collection"), dict) else {}

    subject_id = int(raw["id"])
    name = html.unescape(str(raw.get("name") or ""))
    name_cn = html.unescape(str(raw.get("name_cn") or ""))
    summary = html.unescape(str(raw.get("summary") or "")).strip()

    cover, cover_large = _cover_urls(
        images.get("common"), images.get("medium"), raw.get("image"), images.get("large")
    )

    raw_score = rating.get("score", raw.get("score"))
    score = float(raw_score) if raw_score else None

    raw_rank = rating.get("rank", raw.get("rank"))
    rank = int(raw_rank) if raw_rank else None

    air_date = raw.get("date") or raw.get("air_date") or None
    if air_date is not None:
        air_date = str(air_date).strip() or None

    return {
        "id": subject_id,
        "title": name_cn or name,
        "name": name,
        "name_cn": name_cn,
        "summary": summary,
        "air_date": air_date,
        "cover": cover,
        "cover_large": cover_large,
        "score": score,
        "rank": rank,
        "watching": int(collection.get("doing") or 0),
        "collected": int(collection.get("collect") or 0),
        "url": _https(raw.get("url")) or f"https://bgm.tv/subject/{subject_id}",
    }


def _parse_search_response(raw: Any, limit: int, offset: int) -> SearchResponse:
    if not isinstance(raw, dict) or not isinstance(raw.get("data"), list):
        raise BangumiError("Bangumi 返回的搜索结果格式不正确")

    items: list[AnimeSummary] = []
    for raw_item in raw["data"]:
        if not isinstance(raw_item, dict):
            continue
        try:
            items.append(AnimeSummary(**_extract_subject_common(raw_item)))
        except (KeyError, TypeError, ValueError, ValidationError):
            logger.warning("跳过格式异常的搜索条目：%r", str(raw_item)[:200])

    total = raw.get("total")
    return SearchResponse(
        items=items,
        total=int(total) if isinstance(total, int) and total >= 0 else len(items),
        limit=limit,
        offset=offset,
    )


def _parse_subject_detail(raw: Any) -> AnimeDetailData:
    if not isinstance(raw, dict) or "id" not in raw:
        raise BangumiError("Bangumi 返回的番剧详情格式不正确")

    common = _extract_subject_common(raw)

    raw_tags = raw.get("tags") if isinstance(raw.get("tags"), list) else []
    tags: list[AnimeTag] = []
    for tag in raw_tags:
        if not isinstance(tag, dict) or not tag.get("name"):
            continue
        try:
            tags.append(
                AnimeTag(
                    name=html.unescape(str(tag["name"])),
                    count=int(tag.get("count") or 0),
                )
            )
        except (TypeError, ValueError, ValidationError):
            continue
    tags.sort(key=lambda t: t.count, reverse=True)

    eps = raw.get("eps")
    total_episodes = raw.get("total_episodes")

    return AnimeDetailData(
        **common,
        eps=int(eps) if isinstance(eps, int) and eps > 0 else None,
        total_episodes=(
            int(total_episodes) if isinstance(total_episodes, int) and total_episodes > 0 else None
        ),
        tags=tags[:12],
    )


async def search_anime(
    client: httpx.AsyncClient, keyword: str, limit: int = 20, offset: int = 0
) -> SearchResponse:
    """按关键词搜索动画条目（Bangumi v0 search API，type=2 仅搜动画）。"""
    return await post_search(
        client, {"keyword": keyword, "filter": {"type": [2]}}, limit=limit, offset=offset
    )


async def post_search(
    client: httpx.AsyncClient,
    body: dict[str, Any],
    limit: int,
    offset: int,
    timeout: float | None = None,
) -> SearchResponse:
    """请求 Bangumi 搜索接口。timeout 不填时用共享客户端的默认超时；错误统一转成 BangumiError。"""
    extra = {} if timeout is None else {"timeout": timeout}
    try:
        response = await client.post(
            SEARCH_URL, params={"limit": limit, "offset": offset}, json=body, **extra
        )
        response.raise_for_status()
        raw = response.json()
    except httpx.TimeoutException as exc:
        raise BangumiError("连接 Bangumi 超时，请检查网络或代理设置（ANIPLAY_PROXY）") from exc
    except httpx.HTTPStatusError as exc:
        raise BangumiError(
            f"Bangumi 搜索返回错误状态码 {exc.response.status_code}，请稍后再试"
        ) from exc
    except httpx.HTTPError as exc:
        raise BangumiError(
            f"无法连接 Bangumi：{exc.__class__.__name__}，请检查网络或代理设置（ANIPLAY_PROXY）"
        ) from exc
    except ValueError as exc:
        raise BangumiError("Bangumi 返回的搜索结果不是有效的 JSON") from exc
    return _parse_search_response(raw, limit=limit, offset=offset)


async def _fetch_subject_detail(client: httpx.AsyncClient, subject_id: int) -> AnimeDetailData:
    url = SUBJECT_URL_TEMPLATE.format(subject_id=subject_id)
    try:
        response = await client.get(url)
        if response.status_code == 404:
            raise BangumiNotFoundError(f"Bangumi 上没有找到编号为 {subject_id} 的番剧")
        response.raise_for_status()
        raw = response.json()
    except BangumiNotFoundError:
        raise
    except httpx.TimeoutException as exc:
        raise BangumiError("连接 Bangumi 超时，请检查网络或代理设置（ANIPLAY_PROXY）") from exc
    except httpx.HTTPStatusError as exc:
        raise BangumiError(
            f"Bangumi 返回错误状态码 {exc.response.status_code}，请稍后再试"
        ) from exc
    except httpx.HTTPError as exc:
        raise BangumiError(
            f"无法连接 Bangumi：{exc.__class__.__name__}，请检查网络或代理设置（ANIPLAY_PROXY）"
        ) from exc
    except ValueError as exc:
        raise BangumiError("Bangumi 返回的番剧详情不是有效的 JSON") from exc
    return _parse_subject_detail(raw)


async def get_anime_detail(
    db: aiosqlite.Connection,
    client: httpx.AsyncClient,
    subject_id: int,
    force_refresh: bool = False,
) -> AnimeDetail:
    """获取单部番剧详情，优先使用本地缓存；失败时若有旧缓存则降级返回。"""
    cache_key = f"bangumi:subject:v2:{subject_id}"
    cached: tuple[AnimeDetailData, datetime, bool] | None = None

    entry = await read_cache(db, cache_key)
    if entry is not None:
        try:
            data = AnimeDetailData.model_validate_json(entry.payload)
            cached = (data, entry.fetched_at, entry.is_fresh())
        except ValidationError:
            logger.warning("番剧详情缓存已损坏（%s），将重新获取", cache_key)

    if cached and not force_refresh and cached[2]:
        return AnimeDetail(**cached[0].model_dump(), fetched_at=cached[1])

    try:
        data = await _fetch_subject_detail(client, subject_id)
    except BangumiNotFoundError:
        raise
    except BangumiError as exc:
        if cached is not None:
            logger.warning("刷新番剧详情失败，先返回旧缓存（%s）：%s", subject_id, exc)
            return AnimeDetail(**cached[0].model_dump(), fetched_at=cached[1], stale=True)
        raise

    entry = await write_cache(db, cache_key, data.model_dump_json(), SUBJECT_CACHE_TTL)
    return AnimeDetail(**data.model_dump(), fetched_at=entry.fetched_at)
