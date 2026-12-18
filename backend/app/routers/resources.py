"""资源搜索接口：聚合 Mikan 与 DMHY 的 RSS 资源并解析标题。"""

import time
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.http_client import get_http_client
from app.services.sources import ResourceSearchResponse, search_resources

router = APIRouter(prefix="/api/resources", tags=["resources"])

# 短时缓存：同一部番几分钟内再打开详情页时直接返回，不用再等资源站（走代理常要好几秒）。
# 只缓存在内存里、只给这个接口用；自动追番的定时检查不经过这里，永远查最新的。
SEARCH_CACHE_SECONDS = 5 * 60
SEARCH_CACHE_MAX_ENTRIES = 64


def _search_cache(request: Request) -> dict[tuple[str, str, int], tuple[float, ResourceSearchResponse]]:
    cache = getattr(request.app.state, "resource_search_cache", None)
    if cache is None:
        cache = {}
        request.app.state.resource_search_cache = cache
    return cache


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
    client: httpx.AsyncClient = Depends(get_http_client),
) -> ResourceSearchResponse:
    keyword = q.strip()
    if not keyword:
        raise HTTPException(status_code=422, detail="搜索关键词不能为空")

    cache = _search_cache(request)
    key = (keyword, source, limit)
    now = time.monotonic()
    hit = cache.get(key)
    if hit and not refresh and hit[0] > now:
        return hit[1]

    result = await search_resources(client, keyword=keyword, source=source, limit=limit)
    # 有站点出错（warnings 非空）时不缓存，下次再试
    if not result.warnings:
        cache[key] = (now + SEARCH_CACHE_SECONDS, result)
        while len(cache) > SEARCH_CACHE_MAX_ENTRIES:
            cache.pop(next(iter(cache)))  # 字典按放入顺序排列，最早的在前
    return result
