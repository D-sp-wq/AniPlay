"""新番日历接口：本季每周放送表（数据来自 Bangumi，带本地缓存）。"""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.database import connect
from app.http_client import get_http_client
from app.services.bangumi import BangumiError, CalendarResponse, get_calendar

router = APIRouter(prefix="/api", tags=["calendar"])


@router.get(
    "/calendar",
    response_model=CalendarResponse,
    summary="本季新番每周放送表",
    responses={502: {"description": "Bangumi 无法访问，且本地没有缓存"}},
)
async def calendar(
    request: Request,
    refresh: bool = Query(False, description="忽略缓存，立即从 Bangumi 重新获取"),
    client: httpx.AsyncClient = Depends(get_http_client),
) -> CalendarResponse:
    db = await connect(request.app.state.settings.db_path)
    try:
        return await get_calendar(
            db, client, request.app.state.calendar_guard, force_refresh=refresh
        )
    except BangumiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        await db.close()
