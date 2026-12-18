"""资源搜索接口：聚合 Mikan 与 DMHY 的 RSS 资源并解析标题。"""

from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from app.http_client import get_http_client
from app.services.sources import ResourceSearchResponse, search_resources

router = APIRouter(prefix="/api/resources", tags=["resources"])


@router.get(
    "/search",
    response_model=ResourceSearchResponse,
    summary="检索 Mikan / DMHY 番剧资源",
)
async def search(
    q: str = Query(..., min_length=1, max_length=100, description="搜索关键词（番名）"),
    source: Literal["all", "mikan", "dmhy"] = Query("all", description="资源站筛选"),
    limit: int = Query(40, ge=1, le=100, description="最多返回条数"),
    client: httpx.AsyncClient = Depends(get_http_client),
) -> ResourceSearchResponse:
    keyword = q.strip()
    if not keyword:
        raise HTTPException(status_code=422, detail="搜索关键词不能为空")
    return await search_resources(client, keyword=keyword, source=source, limit=limit)
