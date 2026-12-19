"""番剧搜索与详情接口（数据来自 Bangumi，详情带本地缓存）。"""

import json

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
    raw_title: str = ""
    season: int | None = None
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


class LibraryItem(BaseModel):
    bangumi_id: int
    title: str
    cover: str | None = None
    total_episodes: int | None = None
    subscribed: bool = False
    subscription_id: int | None = None
    enabled: bool = False
    season: int | None = None
    last_checked_at: str | None = None
    last_check_status: str | None = None
    last_check_message: str | None = None
    downloaded_count: int = 0
    downloading_count: int = 0
    needs_attention: int = 0
    latest_activity_at: str | None = None


class LibraryResponse(BaseModel):
    items: list[LibraryItem] = []


def _parse_cache_payload(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


@router.get("/library", response_model=LibraryResponse, summary="我的库：聚合订阅与下载任务中的全部番剧")
async def library(request: Request) -> LibraryResponse:
    db = await connect(request.app.state.settings.db_path)
    try:
        async with db.execute(
            """
            SELECT id, bangumi_id, title, poster_url, season, enabled,
                   last_checked_at, last_check_status, last_check_message, created_at
            FROM subscriptions
            """
        ) as cur:
            subs = await cur.fetchall()

        async with db.execute(
            """
            SELECT id, bangumi_id, raw_title, show_title, season, episode,
                   status, organize_status, created_at
            FROM task_episodes
            WHERE bangumi_id IS NOT NULL
            """
        ) as cur:
            tasks = await cur.fetchall()

        subs_by_id = {row["bangumi_id"]: row for row in subs}
        tasks_by_id: dict[int, list] = {}
        for task in tasks:
            tasks_by_id.setdefault(task["bangumi_id"], []).append(task)

        bangumi_ids = sorted(set(subs_by_id.keys()) | set(tasks_by_id.keys()))
        if not bangumi_ids:
            return LibraryResponse(items=[])

        cache_keys = [f"bangumi:subject:v2:{bid}" for bid in bangumi_ids] + [
            f"bangumi:subject:{bid}" for bid in bangumi_ids
        ]
        cache_rows: dict[str, dict] = {}
        chunk_size = 400
        for i in range(0, len(cache_keys), chunk_size):
            chunk = cache_keys[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            async with db.execute(
                f"SELECT cache_key, payload FROM metadata_cache WHERE cache_key IN ({placeholders})",
                chunk,
            ) as cur:
                for row in await cur.fetchall():
                    cache_rows[row["cache_key"]] = _parse_cache_payload(row["payload"])
    finally:
        await db.close()

    items: list[LibraryItem] = []
    for bid in bangumi_ids:
        sub = subs_by_id.get(bid)
        bid_tasks = tasks_by_id.get(bid, [])
        meta = cache_rows.get(f"bangumi:subject:v2:{bid}") or cache_rows.get(f"bangumi:subject:{bid}") or {}

        seen_episodes: set[str] = set()
        undifferentiated_completed = 0
        downloading_count = 0
        needs_attention = 0
        activity_candidates: list[str] = []
        task_show_title: str | None = None
        task_raw_title: str | None = None
        task_season: int | None = None

        for t in bid_tasks:
            if not task_show_title and t["show_title"]:
                task_show_title = t["show_title"]
            if not task_raw_title and t["raw_title"]:
                task_raw_title = t["raw_title"]
            if task_season is None and t["season"] is not None:
                task_season = t["season"]

            status = t["status"]
            if status in ("completed", "organized"):
                ep = (t["episode"] or "").strip()
                if ep:
                    seen_episodes.add(f"{t['season'] or 1}:{int(ep) if ep.isdigit() else ep}")
                else:
                    undifferentiated_completed += 1
            elif status == "downloading":
                downloading_count += 1

            if status == "failed" or t["organize_status"] == "failed":
                needs_attention += 1

            ts = iso_utc(t["created_at"])
            if ts:
                activity_candidates.append(ts)

        if sub is not None:
            for raw_ts in (sub["last_checked_at"], sub["created_at"]):
                ts = iso_utc(raw_ts)
                if ts:
                    activity_candidates.append(ts)

        cache_title = meta.get("title") or meta.get("name_cn") or meta.get("name")
        title = (
            (sub["title"] if sub and sub["title"] else None)
            or task_show_title
            or cache_title
            or task_raw_title
            or f"Bangumi {bid}"
        )
        cover = (
            meta.get("cover")
            or meta.get("cover_large")
            or (sub["poster_url"] if sub and sub["poster_url"] else None)
            or None
        )
        eps = meta.get("eps")
        total_episodes = eps if eps else meta.get("total_episodes")

        items.append(
            LibraryItem(
                bangumi_id=bid,
                title=title,
                cover=cover,
                total_episodes=total_episodes,
                subscribed=sub is not None,
                subscription_id=sub["id"] if sub else None,
                enabled=bool(sub["enabled"]) if sub else False,
                season=sub["season"] if sub else task_season,
                last_checked_at=iso_utc(sub["last_checked_at"]) if sub else None,
                last_check_status=sub["last_check_status"] if sub else None,
                last_check_message=sub["last_check_message"] if sub else None,
                downloaded_count=len(seen_episodes) + undifferentiated_completed,
                downloading_count=downloading_count,
                needs_attention=needs_attention,
                latest_activity_at=max(activity_candidates) if activity_candidates else None,
            )
        )

    items.sort(
        key=lambda item: (
            item.needs_attention > 0,
            item.downloading_count > 0,
            item.latest_activity_at or "",
        ),
        reverse=True,
    )
    return LibraryResponse(items=items)


@router.get("/{subject_id}/progress", response_model=AnimeProgress, summary="这部番我追到哪了：订阅状态和每一集的下载/整理情况")
async def progress(request: Request, subject_id: int = Path(..., ge=1)) -> AnimeProgress:
    db = await connect(request.app.state.settings.db_path)
    try:
        async with db.execute("SELECT * FROM subscriptions WHERE bangumi_id = ?", (subject_id,)) as cur:
            sub = await cur.fetchone()
        async with db.execute(
            """
            SELECT id, raw_title, season, episode, status, progress, organize_status, organize_error, organize_note, error_message
            FROM task_episodes WHERE bangumi_id = ? ORDER BY episode, id
            """,
            (subject_id,),
        ) as cur:
            tasks = await cur.fetchall()
    finally:
        await db.close()
    episodes = [
        EpisodeProgress(
            task_id=t["id"], raw_title=t["raw_title"], season=t["season"],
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
