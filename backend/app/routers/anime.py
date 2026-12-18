"""番剧搜索与详情接口（数据来自 Bangumi，详情带本地缓存）。"""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel

from app.database import connect
from app.http_client import get_http_client
from app.timeutil import iso_utc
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


class EpisodeProgress(BaseModel):
    task_id: int
    episode: str | None
    status: str  # downloading / paused / completed / failed / organized
    progress: float
    organize_status: str
    note: str | None = None


class AnimeProgress(BaseModel):
    subscribed: bool
    subscription_id: int | None = None
    enabled: bool = False
    last_check_status: str | None = None
    last_check_message: str | None = None
    last_checked_at: str | None = None
    episodes: list[EpisodeProgress] = []
    downloaded: int = 0  # 已下载或已整理的集数
    needs_attention: int = 0


@router.get("/{subject_id}/progress", response_model=AnimeProgress, summary="这部番我追到哪了：订阅状态和每一集的下载/整理情况")
async def progress(request: Request, subject_id: int = Path(..., ge=1)) -> AnimeProgress:
    db = await connect(request.app.state.settings.db_path)
    try:
        async with db.execute("SELECT * FROM subscriptions WHERE bangumi_id = ?", (subject_id,)) as cur:
            sub = await cur.fetchone()
        async with db.execute(
            """
            SELECT id, episode, status, progress, organize_status, organize_error, organize_note, error_message
            FROM download_tasks WHERE bangumi_id = ? ORDER BY episode, id
            """,
            (subject_id,),
        ) as cur:
            tasks = await cur.fetchall()
    finally:
        await db.close()
    episodes = [
        EpisodeProgress(
            task_id=t["id"],
            episode=t["episode"],
            status=t["status"],
            progress=float(t["progress"] or 0),
            organize_status=t["organize_status"],
            note=t["organize_error"] or t["error_message"] or t["organize_note"],
        )
        for t in tasks
    ]
    return AnimeProgress(
        subscribed=sub is not None,
        subscription_id=sub["id"] if sub else None,
        enabled=bool(sub["enabled"]) if sub else False,
        last_check_status=sub["last_check_status"] if sub else None,
        last_check_message=sub["last_check_message"] if sub else None,
        last_checked_at=iso_utc(sub["last_checked_at"]) if sub else None,
        episodes=episodes,
        downloaded=sum(1 for e in episodes if e.status in ("completed", "organized")),
        needs_attention=sum(
            1 for e in episodes if e.status == "failed" or e.organize_status == "failed"
        ),
    )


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
