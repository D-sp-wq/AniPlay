"""新番日历接口：本季每周放送表和往季番剧（数据来自 Bangumi，带本地缓存）。"""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.database import connect
from app.http_client import get_http_client
from app.services.bangumi import BangumiError, CalendarResponse, get_calendar
from app.services.seasons import (
    SeasonKind,
    SeasonMonth,
    SeasonResponse,
    SeasonSort,
    get_season,
)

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


@router.get(
    "/calendar/season",
    response_model=SeasonResponse,
    summary="某一季开播的番剧（可看以前的季度）",
    responses={502: {"description": "Bangumi 无法访问，且本地没有缓存"}},
)
async def season(
    request: Request,
    year: int = Query(..., ge=1960, le=2100, description="年份"),
    month: SeasonMonth = Query(..., description="季度的第一个月：1、4、7、10"),
    sort: SeasonSort = Query("heat", description="heat 按热度，score 按评分"),
    kind: SeasonKind = Query("all", description="类型：all / tv / web / movie（剧场版）"),
    offset: int = Query(0, ge=0, le=5000, description="偏移量，每页 20 部"),
    refresh: bool = Query(False, description="忽略缓存，立即从 Bangumi 重新获取"),
    client: httpx.AsyncClient = Depends(get_http_client),
) -> SeasonResponse:
    db = await connect(request.app.state.settings.db_path)
    try:
        return await get_season(
            db, client, year, month, sort=sort, kind=kind, offset=offset, force_refresh=refresh
        )
    except BangumiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        await db.close()
