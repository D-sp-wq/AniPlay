"""番剧搜索与详情接口（数据来自 Bangumi，详情带本地缓存）。"""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from app.database import connect
from app.http_client import get_http_client
from app.services.bangumi import (
    AnimeDetail,
    BangumiError,
    BangumiNotFoundError,
    SearchResponse,
    get_anime_detail,
    search_anime,
)

router = APIRouter(prefix="/api/anime", tags=["anime"])


@router.get(
    "/search",
    response_model=SearchResponse,
    summary="按关键词搜索番剧",
    responses={502: {"description": "Bangumi 无法访问"}},
)
async def search(
    q: str = Query(..., min_length=1, max_length=100, description="搜索关键词"),
    limit: int = Query(20, ge=1, le=50, description="每页数量"),
    offset: int = Query(0, ge=0, description="偏移量"),
    client: httpx.AsyncClient = Depends(get_http_client),
) -> SearchResponse:
    keyword = q.strip()
    if not keyword:
        raise HTTPException(status_code=422, detail="搜索关键词不能为空")
    try:
        return await search_anime(client, keyword=keyword, limit=limit, offset=offset)
    except BangumiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get(
    "/{subject_id}",
    response_model=AnimeDetail,
    summary="获取单部番剧详情",
    responses={
        404: {"description": "未找到该番剧"},
        502: {"description": "Bangumi 无法访问，且本地没有缓存"},
    },
)
async def detail(
    request: Request,
    subject_id: int = Path(..., ge=1, description="Bangumi 条目 ID"),
    refresh: bool = Query(False, description="忽略缓存，立即从 Bangumi 重新获取"),
    client: httpx.AsyncClient = Depends(get_http_client),
) -> AnimeDetail:
    db = await connect(request.app.state.settings.db_path)
    try:
        return await get_anime_detail(db, client, subject_id=subject_id, force_refresh=refresh)
    except BangumiNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BangumiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        await db.close()
