"""下载任务管理接口：推送至 qBittorrent、info_hash 去重、进度查询与任务控制。"""

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from app.database import connect
from app.services.downloaders import DownloaderError, QBittorrentDownloader, TorrentStatus
from app.services.organize_service import TaskNotFound, organize_task
from app.services.settings_store import AppSettingsInternal, read_app_settings
from app.services.sources.base import extract_info_hash

router = APIRouter(prefix="/api/downloads", tags=["downloads"])


class CreateDownloadRequest(BaseModel):
    raw_title: str = Field(..., min_length=1, max_length=500)
    magnet_or_torrent: str = Field(..., min_length=1, max_length=2000)
    bangumi_id: int | None = None
    episode: str | None = None
    info_hash: str | None = None
    subscription_id: int | None = None
    show_title: str | None = Field(default=None, max_length=200)  # 整理时用的番名
    season: int | None = Field(default=None, ge=1, le=99)


class DownloadTaskItem(BaseModel):
    id: int
    subscription_id: int | None
    bangumi_id: int | None
    raw_title: str
    episode: str | None
    magnet_or_torrent: str
    info_hash: str | None
    downloader: str
    external_gid: str | None
    status: str
    progress: float
    size_bytes: int
    dlspeed: int = 0
    upspeed: int = 0
    qb_state: str | None = None
    file_path: str | None
    error_message: str | None
    created_at: str
    show_title: str | None = None
    season: int | None = None
    organize_status: str = "pending"  # pending / done / failed
    organize_error: str | None = None
    organized_path: str | None = None


class DownloadListResponse(BaseModel):
    items: list[DownloadTaskItem]
    qb_connected: bool
    qb_error: str | None = None


def _build_qb(app_settings: AppSettingsInternal) -> QBittorrentDownloader:
    return QBittorrentDownloader(
        base_url=app_settings.qb_url,
        username=app_settings.qb_username,
        password=app_settings.qb_password,
    )


def _map_qb_state(qb_state: str, progress: float) -> str:
    lowered = qb_state.lower()
    if progress >= 1.0 or lowered in ("uploading", "stalledup", "queuedup", "forcedup", "pausedup", "stoppedup"):
        return "completed"
    if lowered in ("pauseddl", "stoppeddl"):
        return "paused"
    if lowered in ("error", "missingfiles"):
        return "failed"
    return "downloading"


@router.get("", response_model=DownloadListResponse, summary="获取下载任务列表")
async def list_downloads(request: Request) -> DownloadListResponse:
    db = await connect(request.app.state.settings.db_path)
    try:
        app_settings = await read_app_settings(db)
        async with db.execute(
            """
            SELECT id, subscription_id, bangumi_id, raw_title, episode, magnet_or_torrent,
                   info_hash, downloader, external_gid, status, progress, size_bytes,
                   file_path, error_message, created_at,
                   show_title, season, organize_status, organize_error, organized_path
            FROM download_tasks
            ORDER BY id DESC
            """
        ) as cursor:
            rows = await cursor.fetchall()
    finally:
        await db.close()

    qb_map: dict[str, TorrentStatus] = {}
    qb_connected = True
    qb_error: str | None = None
    try:
        torrents = await _build_qb(app_settings).list_torrents()
        qb_map = {t.gid: t for t in torrents if t.gid}
    except DownloaderError as exc:
        qb_connected = False
        qb_error = str(exc)

    items: list[DownloadTaskItem] = []
    for row in rows:
        info_hash = (row["info_hash"] or "").lower() or None
        live = qb_map.get(info_hash) if info_hash else None
        status = _map_qb_state(live.state, live.progress) if live else str(row["status"])
        progress = live.progress if live else float(row["progress"] or 0.0)
        size_bytes = live.size_bytes if live and live.size_bytes > 0 else int(row["size_bytes"] or 0)
        items.append(
            DownloadTaskItem(
                id=int(row["id"]),
                subscription_id=row["subscription_id"],
                bangumi_id=row["bangumi_id"],
                raw_title=str(row["raw_title"]),
                episode=row["episode"],
                magnet_or_torrent=str(row["magnet_or_torrent"]),
                info_hash=info_hash,
                downloader=str(row["downloader"]),
                external_gid=row["external_gid"] or info_hash,
                status=status,
                progress=progress,
                size_bytes=size_bytes,
                dlspeed=live.dlspeed if live else 0,
                upspeed=live.upspeed if live else 0,
                qb_state=live.state if live else None,
                file_path=live.save_path if live and live.save_path else row["file_path"],
                error_message=row["error_message"],
                created_at=str(row["created_at"]),
                show_title=row["show_title"],
                season=row["season"],
                organize_status=str(row["organize_status"]),
                organize_error=row["organize_error"],
                organized_path=row["organized_path"],
            )
        )

    return DownloadListResponse(items=items, qb_connected=qb_connected, qb_error=qb_error)


@router.post("", response_model=DownloadTaskItem, status_code=201, summary="推送一键下载任务")
async def create_download(request: Request, body: CreateDownloadRequest) -> DownloadTaskItem:
    resolved_hash = (
        body.info_hash.strip().lower()
        if body.info_hash and body.info_hash.strip()
        else extract_info_hash(magnet=body.magnet_or_torrent, torrent_url=body.magnet_or_torrent)
    )

    db = await connect(request.app.state.settings.db_path)
    try:
        if resolved_hash:
            async with db.execute(
                "SELECT id FROM download_tasks WHERE info_hash = ?", (resolved_hash,)
            ) as cursor:
                existing = await cursor.fetchone()
            if existing is not None:
                raise HTTPException(status_code=409, detail="该资源已在下载列表中，已自动去重")

        app_settings = await read_app_settings(db)
        qb = _build_qb(app_settings)
        try:
            await qb.add_torrent(
                body.magnet_or_torrent.strip(),
                save_path=app_settings.download_dir,
                upload_limit_kbps=app_settings.upload_limit_kbps,
            )
        except DownloaderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        cursor = await db.execute(
            """
            INSERT INTO download_tasks (
                subscription_id, bangumi_id, raw_title, episode,
                magnet_or_torrent, info_hash, downloader, external_gid, status,
                show_title, season
            )
            VALUES (?, ?, ?, ?, ?, ?, 'qbittorrent', ?, 'downloading', ?, ?)
            """,
            (
                body.subscription_id,
                body.bangumi_id,
                body.raw_title.strip(),
                body.episode,
                body.magnet_or_torrent.strip(),
                resolved_hash,
                resolved_hash,
                (body.show_title or "").strip() or None,
                body.season,
            ),
        )
        task_id = cursor.lastrowid
        await db.commit()

        async with db.execute(
            """
            SELECT id, subscription_id, bangumi_id, raw_title, episode, magnet_or_torrent,
                   info_hash, downloader, external_gid, status, progress, size_bytes,
                   file_path, error_message, created_at,
                   show_title, season, organize_status, organize_error, organized_path
            FROM download_tasks WHERE id = ?
            """,
            (task_id,),
        ) as cur:
            row = await cur.fetchone()
    finally:
        await db.close()

    assert row is not None
    return DownloadTaskItem(
        id=int(row["id"]),
        subscription_id=row["subscription_id"],
        bangumi_id=row["bangumi_id"],
        raw_title=str(row["raw_title"]),
        episode=row["episode"],
        magnet_or_torrent=str(row["magnet_or_torrent"]),
        info_hash=row["info_hash"],
        downloader=str(row["downloader"]),
        external_gid=row["external_gid"],
        status=str(row["status"]),
        progress=float(row["progress"] or 0.0),
        size_bytes=int(row["size_bytes"] or 0),
        file_path=row["file_path"],
        error_message=row["error_message"],
        created_at=str(row["created_at"]),
        show_title=row["show_title"],
        season=row["season"],
        organize_status=str(row["organize_status"]),
        organize_error=row["organize_error"],
        organized_path=row["organized_path"],
    )


async def _get_task_or_404(db, task_id: int):
    async with db.execute(
        "SELECT id, info_hash, external_gid FROM download_tasks WHERE id = ?", (task_id,)
    ) as cursor:
        row = await cursor.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="下载任务不存在")
    return row


@router.post("/{task_id}/pause", summary="暂停下载任务")
async def pause_download(request: Request, task_id: int = Path(..., ge=1)) -> dict[str, str]:
    db = await connect(request.app.state.settings.db_path)
    try:
        row = await _get_task_or_404(db, task_id)
        target_hash = row["external_gid"] or row["info_hash"]
        if target_hash:
            app_settings = await read_app_settings(db)
            try:
                await _build_qb(app_settings).pause(str(target_hash))
            except DownloaderError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
        await db.execute(
            "UPDATE download_tasks SET status = 'paused', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (task_id,),
        )
        await db.commit()
    finally:
        await db.close()
    return {"status": "paused"}


@router.post("/{task_id}/resume", summary="恢复下载任务")
async def resume_download(request: Request, task_id: int = Path(..., ge=1)) -> dict[str, str]:
    db = await connect(request.app.state.settings.db_path)
    try:
        row = await _get_task_or_404(db, task_id)
        target_hash = row["external_gid"] or row["info_hash"]
        if target_hash:
            app_settings = await read_app_settings(db)
            try:
                await _build_qb(app_settings).resume(str(target_hash))
            except DownloaderError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
        await db.execute(
            "UPDATE download_tasks SET status = 'downloading', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (task_id,),
        )
        await db.commit()
    finally:
        await db.close()
    return {"status": "downloading"}


@router.delete("/{task_id}", summary="删除下载任务（默认保留已下载文件）")
async def delete_download(
    request: Request,
    task_id: int = Path(..., ge=1),
    delete_files: bool = Query(False, description="是否同时删除本地已下载文件"),
) -> dict[str, str]:
    db = await connect(request.app.state.settings.db_path)
    try:
        row = await _get_task_or_404(db, task_id)
        target_hash = row["external_gid"] or row["info_hash"]
        if target_hash:
            app_settings = await read_app_settings(db)
            try:
                await _build_qb(app_settings).delete(str(target_hash), delete_files=delete_files)
            except DownloaderError:
                # 即使 qB 中种子已被手动清理，仍允许从 AniPlay 记录中移除
                pass
        await db.execute("DELETE FROM download_tasks WHERE id = ?", (task_id,))
        await db.commit()
    finally:
        await db.close()
    return {"status": "deleted"}


class OrganizeResponse(BaseModel):
    status: str  # done / failed / not_ready / already_done
    message: str
    moved: list[str] = []
    skipped: list[str] = []


@router.post("/{task_id}/organize", response_model=OrganizeResponse, summary="立即整理（失败后重试）")
async def organize_download(request: Request, task_id: int = Path(..., ge=1)) -> OrganizeResponse:
    try:
        outcome = await organize_task(request.app, task_id)
    except TaskNotFound as exc:
        raise HTTPException(status_code=404, detail="下载任务不存在") from exc
    return OrganizeResponse(
        status=outcome.status,
        message=outcome.message,
        moved=outcome.moved,
        skipped=outcome.skipped,
    )
