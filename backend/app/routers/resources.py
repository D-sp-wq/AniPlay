"""资源搜索接口：聚合 Mikan 与 DMHY 的 RSS 资源并解析标题。"""

import asyncio
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.database import connect
from app.http_client import get_http_client
from app.services.resource_warmup import DEEP_LIMIT, cached_search
from app.services.sources import ResourceSearchResponse
from app.services.subject_matching import (
    apply_match,
    get_match_info,
    merge_responses,
    usable_count,
    wide_keyword,
)

# 新的一季会把旧季的资源挤到后面：过滤后剩得太少时，再往更早的资源里找（最多 DEEP_LIMIT 条）
DEEP_RETURN_LIMIT = 200

router = APIRouter(prefix="/api/resources", tags=["resources"])


@router.get(
    "/search",
    response_model=ResourceSearchResponse,
    summary="检索 Mikan / DMHY 番剧资源",
)
async def search(
    request: Request,
    q: str = Query(..., min_length=1, max_length=100, description="搜索关键词（番名）"),
    source: Literal["all", "mikan", "dmhy"] = Query("all", description="资源站筛选"),
    limit: int = Query(40, ge=1, le=100, description="最多返回条数"),
    refresh: bool = Query(False, description="跳过几分钟内的缓存，重新查询资源站"),
    bangumi_id: int | None = Query(None, ge=1, description="番剧编号：填了就去掉别的作品的资源，并换算成本季集数"),
    title: str = Query("", max_length=200, description="番剧标题，和 bangumi_id 一起传"),
    client: httpx.AsyncClient = Depends(get_http_client),
) -> ResourceSearchResponse:
    keyword = q.strip()
    if not keyword:
        raise HTTPException(status_code=422, detail="搜索关键词不能为空")
    # 短时缓存和后台预检索见 services/resource_warmup.py
    search_job = cached_search(request.app, client, keyword=keyword, source=source, limit=limit, refresh=refresh)
    if bangumi_id is None or not title.strip():
        return await search_job

    jobs = [search_job]
    # 用户自己换了关键词时只搜用户写的
    wide = wide_keyword(keyword) if keyword == title.strip() else None
    if wide:
        jobs.append(cached_search(
            request.app, client, keyword=wide, source=source, limit=DEEP_LIMIT, refresh=refresh
        ))
    info, result, *more = await asyncio.gather(
        get_match_info(request.app, client, bangumi_id, title.strip()), *jobs
    )
    db = await connect(request.app.state.settings.db_path)
    try:
        async with db.execute(
            "SELECT season, episode_offset FROM subscriptions WHERE bangumi_id = ?", (bangumi_id,)
        ) as cursor:
            sub = await cursor.fetchone()
    finally:
        await db.close()
    # 用户自己填了集数偏移时听用户的，页面会按那个数字换算
    if info is None:
        return result
    season = int(sub["season"]) if sub else info.season
    convert = not (sub and sub["episode_offset"])
    if more and info.offset and convert:
        matched = apply_match(merge_responses(result, more[0]), info, season=season)
        matched.items = matched.items[:DEEP_RETURN_LIMIT]
        return matched
    matched = apply_match(result, info, season=season, convert_episodes=convert)
    if len(result.items) < limit or usable_count(matched.items, season) >= limit // 2:
        return matched
    deep = await cached_search(
        request.app, client, keyword=keyword, source=source, limit=DEEP_LIMIT, refresh=refresh
    )
    if not deep.items:  # 第二次没查到（比如资源站刚好断了），先用已有的，并告诉页面结果可能不全
        matched.warnings = [*matched.warnings, *deep.warnings]
        return matched
    matched = apply_match(deep, info, season=season, convert_episodes=convert)
    # 本季的排前面，别的季只在有空位时保留
    matched.items.sort(key=lambda i: i.parsed.season_explicit and i.parsed.season != season)
    matched.items = matched.items[:DEEP_RETURN_LIMIT]
    return matched
