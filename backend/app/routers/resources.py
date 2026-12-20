"""资源搜索接口：聚合 Mikan 与 DMHY 的 RSS 资源并解析标题。"""

from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.http_client import get_http_client
from app.services.resource_warmup import cached_search
from app.services.sources import ResourceSearchResponse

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
    client: httpx.AsyncClient = Depends(get_http_client),
) -> ResourceSearchResponse:
    keyword = q.strip()
    if not keyword:
        raise HTTPException(status_code=422, detail="搜索关键词不能为空")
    # 短时缓存和后台预检索见 services/resource_warmup.py
    return await cached_search(request.app, client, keyword=keyword, source=source, limit=limit, refresh=refresh)
