"""活动记录与整体状态：给界面的“首页提示”和“活动”页用。"""

import asyncio
import shutil
from pathlib import Path

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from app import __version__
from app.database import connect, get_schema_version
from app.services import download_service
from app.services.downloaders import DownloaderError
from app.services.jellyfin import JellyfinClient, JellyfinError
from app.services.settings_store import read_app_settings
from app.backup import backup_database, last_backup_time
from app.timeutil import iso_utc

router = APIRouter(prefix="/api", tags=["status"])


class EventItem(BaseModel):
    id: int
    created_at: str | None
    level: str
    kind: str
    message: str
    bangumi_id: int | None = None
    subscription_id: int | None = None
    task_id: int | None = None


class EventList(BaseModel):
    items: list[EventItem]


@router.get("/events", response_model=EventList, summary="最近的活动记录（新的在前）")
async def list_events(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    before_id: int | None = Query(None, ge=1, description="只要比这个 id 更早的（翻页用）"),
    level: str | None = Query(None, pattern="^(info|warn|error)$"),
) -> EventList:
    where, params = [], []
    if before_id:
        where.append("id < ?")
        params.append(before_id)
    if level:
        where.append("level = ?")
        params.append(level)
    sql = "SELECT * FROM events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    db = await connect(request.app.state.settings.db_path)
    try:
        async with db.execute(sql, (*params, limit)) as cursor:
            rows = await cursor.fetchall()
    finally:
        await db.close()
    return EventList(
        items=[
            EventItem(
                id=r["id"],
                created_at=iso_utc(r["created_at"]),
                level=r["level"],
                kind=r["kind"],
                message=r["message"],
                bangumi_id=r["bangumi_id"],
                subscription_id=r["subscription_id"],
                task_id=r["task_id"],
            )
            for r in rows
        ]
    )


class ServiceState(BaseModel):
    ok: bool
    configured: bool = True
    detail: str | None = None


class DiskState(BaseModel):
    path: str
    free_bytes: int | None = None
    total_bytes: int | None = None


class StatusResponse(BaseModel):
    version: str
    schema_version: int
    qbittorrent: ServiceState
    jellyfin: ServiceState
    scheduler_enabled: bool
    last_poll_at: str | None = None
    last_organize_check_at: str | None = None
    download_disk: DiskState
    media_disk: DiskState
    subscriptions: int
    active_downloads: int
    needs_attention: int  # 整理失败、下载失败的任务数量
    last_backup_at: str | None = None


async def _qb_state(settings) -> ServiceState:
    try:
        version = await asyncio.wait_for(download_service.build_qb(settings).test_connection(), 5)
        return ServiceState(ok=True, detail=f"qBittorrent {version}")
    except (DownloaderError, asyncio.TimeoutError) as exc:
        return ServiceState(ok=False, detail=str(exc) or "连接超时")


async def _jellyfin_state(settings) -> ServiceState:
    client = JellyfinClient(settings.jellyfin_url, settings.jellyfin_api_key)
    if not client.configured:
        return ServiceState(ok=False, configured=False, detail="还没有连接 Jellyfin")
    try:
        version = await asyncio.wait_for(client.test_connection(), 5)
        return ServiceState(ok=True, detail=f"Jellyfin {version}")
    except (JellyfinError, asyncio.TimeoutError) as exc:
        return ServiceState(ok=False, detail=str(exc) or "连接超时")


def _disk(path_text: str) -> DiskState:
    try:
        path = Path(path_text)
        while not path.exists() and path != path.parent:
            path = path.parent  # 目录还没创建时，看它上级所在的磁盘
        usage = shutil.disk_usage(path)
        return DiskState(path=path_text, free_bytes=usage.free, total_bytes=usage.total)
    except OSError:
        return DiskState(path=path_text)


@router.get("/status", response_model=StatusResponse, summary="整体状态：下载器、Jellyfin、后台任务、磁盘、待处理事项")
async def status(request: Request) -> StatusResponse:
    app = request.app
    db = await connect(app.state.settings.db_path)
    try:
        schema_version = await get_schema_version(db)
        app_settings = await read_app_settings(db)
        async with db.execute("SELECT COUNT(*) AS n FROM subscriptions") as cur:
            subs = (await cur.fetchone())["n"]
        async with db.execute(
            "SELECT COUNT(*) AS n FROM download_tasks WHERE status = 'downloading'"
        ) as cur:
            active = (await cur.fetchone())["n"]
        async with db.execute(
            "SELECT COUNT(*) AS n FROM download_tasks WHERE organize_status = 'failed' OR status = 'failed'"
        ) as cur:
            attention = (await cur.fetchone())["n"]
    finally:
        await db.close()

    qb, jf, dl_disk, media_disk = await asyncio.gather(
        _qb_state(app_settings),
        _jellyfin_state(app_settings),
        asyncio.to_thread(_disk, app_settings.download_dir),
        asyncio.to_thread(_disk, app_settings.media_dir),
    )
    runs = getattr(app.state, "job_runs", {})
    return StatusResponse(
        version=__version__,
        schema_version=schema_version,
        qbittorrent=qb,
        jellyfin=jf,
        scheduler_enabled=app.state.scheduler is not None,
        last_poll_at=runs.get("poll"),
        last_organize_check_at=runs.get("organize"),
        download_disk=dl_disk,
        media_disk=media_disk,
        subscriptions=subs,
        active_downloads=active,
        needs_attention=attention,
        last_backup_at=_iso(last_backup_time(app.state.settings.db_path)),
    )


def _iso(moment) -> str | None:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ") if moment else None


class BackupResult(BaseModel):
    ok: bool
    file: str | None = None
    created_at: str | None = None


@router.post("/backup", response_model=BackupResult, summary="立刻备份一份数据库")
async def backup_now(request: Request) -> BackupResult:
    target = await asyncio.to_thread(backup_database, request.app.state.settings.db_path, "-manual")
    if target is None:
        return BackupResult(ok=False)
    return BackupResult(ok=True, file=target.name, created_at=_iso(last_backup_time(request.app.state.settings.db_path)))
