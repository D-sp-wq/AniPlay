"""下载任务管理接口：推送至 qBittorrent、info_hash 去重、进度查询与任务控制。"""

import mimetypes
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.services.subscription_rules import episode_key
from app.services.parser import parse_title
from app.services.events import record_event
from app.services.media_stream import resolve_task_video
from app.timeutil import iso_utc
from app.database import connect
from app.services import download_service
from app.services.download_service import (
    DuplicateDownload,
    InvalidDownloadTarget,
    push_download,
)
from app.services.downloaders import DownloaderError, TorrentRejected, TorrentStatus
from app.services.organize_service import TaskNotFound, organize_task
from app.services.settings_store import read_app_settings

router = APIRouter(prefix="/api/downloads", tags=["downloads"])


class CreateDownloadRequest(BaseModel):
    raw_title: str = Field(..., min_length=1, max_length=500)
    # 动漫花园的磁力链接带一长串 tracker，实测可达 5000 多个字符
    magnet_or_torrent: str = Field(..., min_length=1, max_length=10000)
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
    organize_note: str | None = None  # 跳过的文件、Jellyfin 通知失败等补充说明


class DownloadListResponse(BaseModel):
    items: list[DownloadTaskItem]
    has_more: bool
    qb_connected: bool
    qb_error: str | None = None


@router.get("", response_model=DownloadListResponse, summary="获取下载任务列表")
async def list_downloads(
    request: Request,
    attention: bool = Query(False),
    offset: int = Query(0, ge=0),
    limit: int = Query(300, ge=1, le=1000, description="最多返回多少条（新的在前）"),
) -> DownloadListResponse:
    db = await connect(request.app.state.settings.db_path)
    try:
        app_settings = await read_app_settings(db)
        async with db.execute(
            """
            SELECT id, subscription_id, bangumi_id, raw_title, episode, magnet_or_torrent,
                   info_hash, downloader, external_gid, status, progress, size_bytes,
                   file_path, error_message, created_at,
                   show_title, season, organize_status, organize_error, organized_path, organize_note, organize_plan
            FROM download_tasks
            WHERE (? = 0 OR status = 'failed' OR organize_status = 'failed')
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (int(attention), limit + 1, offset),
        ) as cursor:
            rows = await cursor.fetchall()
    finally:
        await db.close()

    qb_map: dict[str, TorrentStatus] = {}
    qb_connected = True
    qb_error: str | None = None
    try:
        torrents = await download_service.build_qb(app_settings).list_torrents()
        qb_map = {t.gid: t for t in torrents if t.gid}
    except DownloaderError as exc:
        qb_connected = False
        qb_error = str(exc)

    items: list[DownloadTaskItem] = []
    for row in rows[:limit]:
        info_hash = (row["info_hash"] or "").lower() or None
        live = qb_map.get(info_hash) if info_hash and row["organize_status"] != "done" else None
        status = download_service.map_qb_state(live.state, live.progress) if live else str(row["status"])
        error_message = row["error_message"]
        if live is not None and status == "failed" and not error_message:
            error_message = f"qBittorrent 报告出错（状态：{live.state}）。常见原因：下载目录不可写、磁盘已满或文件被移走"
        if (live is None and qb_connected and status == "downloading"
                and not row["organize_plan"] and download_service.is_stale(row["created_at"])):
            # qBittorrent 里根本没有这个任务（添加时静默失败），不要永远显示“下载中 0%”
            status = "failed"
            error_message = error_message or download_service.STALE_MESSAGE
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
                error_message=error_message,
                created_at=iso_utc(row["created_at"]) or "",
                show_title=row["show_title"],
                season=row["season"],
                organize_status=str(row["organize_status"]),
                organize_error=row["organize_error"],
                organized_path=row["organized_path"],
                organize_note=row["organize_note"],
            )
        )

    return DownloadListResponse(items=items, has_more=len(rows) > limit, qb_connected=qb_connected, qb_error=qb_error)


@router.post("", response_model=DownloadTaskItem, status_code=201, summary="推送一键下载任务")
async def create_download(request: Request, body: CreateDownloadRequest) -> DownloadTaskItem:
    db = await connect(request.app.state.settings.db_path)
    try:
        app_settings = await read_app_settings(db)
        if body.subscription_id is not None:
            async with db.execute("SELECT * FROM subscriptions WHERE id=?", (body.subscription_id,)) as cur:
                sub = await cur.fetchone()
            if not sub or body.bangumi_id not in (None, sub["bangumi_id"]):
                raise HTTPException(409, "订阅与当前番剧不匹配，请刷新")
            parsed = parse_title(body.raw_title)
            if parsed.season_explicit and parsed.season != sub["season"]:
                raise HTTPException(422, "该资源不属于订阅季度")
            body.bangumi_id = sub["bangumi_id"]
            body.season = sub["season"]
            number = episode_key(body.episode, sub["episode_offset"])
            if number:
                body.episode = f"{int(number):02d}"
        try:
            task_id = await push_download(
                db,
                app_settings,
                http_client=request.app.state.http_client,
                raw_title=body.raw_title,
                target=body.magnet_or_torrent,
                bangumi_id=body.bangumi_id,
                episode=body.episode,
                info_hash=body.info_hash,
                subscription_id=body.subscription_id,
                show_title=body.show_title,
                season=body.season,
            )
        except DuplicateDownload as exc:
            raise HTTPException(status_code=409, detail="该资源已在下载列表中，已自动去重") from exc
        except InvalidDownloadTarget as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except TorrentRejected as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except DownloaderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        async with db.execute(
            """
            SELECT id, subscription_id, bangumi_id, raw_title, episode, magnet_or_torrent,
                   info_hash, downloader, external_gid, status, progress, size_bytes,
                   file_path, error_message, created_at,
                   show_title, season, organize_status, organize_error, organized_path, organize_note, organize_plan
            FROM download_tasks WHERE id = ?
            """,
            (task_id,),
        ) as cur:
            row = await cur.fetchone()
        await record_event(
            db, "download", f"已开始下载：{(body.show_title or body.raw_title)[:80]}",
            task_id=task_id, bangumi_id=body.bangumi_id, subscription_id=body.subscription_id,
        )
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
        created_at=iso_utc(row["created_at"]) or "",
        show_title=row["show_title"],
        season=row["season"],
        organize_status=str(row["organize_status"]),
        organize_error=row["organize_error"],
        organized_path=row["organized_path"],
        organize_note=row["organize_note"],
    )


async def _get_task_or_404(db, task_id: int):
    async with db.execute(
        "SELECT id, info_hash, external_gid, organize_status, qb_added_on FROM download_tasks WHERE id = ?", (task_id,)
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
        if row["organize_status"] == "done":
            raise HTTPException(409, "已整理的历史任务无法控制下载器")
        target_hash = row["external_gid"] or row["info_hash"]
        if target_hash:
            app_settings = await read_app_settings(db)
            try:
                await download_service.build_qb(app_settings).pause(str(target_hash))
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
        if row["organize_status"] == "done":
            raise HTTPException(409, "已整理的历史任务无法控制下载器")
        target_hash = row["external_gid"] or row["info_hash"]
        if target_hash:
            app_settings = await read_app_settings(db)
            try:
                await download_service.build_qb(app_settings).resume(str(target_hash))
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
    force: bool = Query(False, description="qBittorrent 连不上时，只删除 AniPlay 里的记录"),
) -> dict[str, str]:
    async with request.app.state.organize_lock:
        return await _delete_locked(request, task_id, delete_files, force)


async def _delete_locked(request: Request, task_id: int, delete_files: bool, force: bool) -> dict[str, str]:
    db = await connect(request.app.state.settings.db_path)
    try:
        row = await _get_task_or_404(db, task_id)
        async with db.execute("SELECT organize_plan FROM download_tasks WHERE id = ?", (task_id,)) as cur:
            journal = (await cur.fetchone())["organize_plan"]
        if journal and not force:
            raise HTTPException(
                status_code=409,
                detail="这个任务整理到一半被打断了，文件还没全部归位。请先点“整理”让它完成；"
                "如果文件已经不在了，可以强制删除这条记录",
            )
        target_hash = row["external_gid"] or row["info_hash"]
        history = row["organize_status"] == "done"
        if delete_files and (history or force or not target_hash):
            raise HTTPException(status_code=409, detail="只能删除记录，不能从历史任务删除文件")
        if target_hash and not history and not force:
            qb = download_service.build_qb(await read_app_settings(db))
            try:
                if delete_files:
                    live = next((t for t in await qb.list_torrents() if t.gid == target_hash), None)
                    if (not live or live.category != "aniplay" or not live.added_on
                            or live.added_on != row["qb_added_on"]):
                        raise HTTPException(status_code=409, detail="无法确认下载归属，请等待进度同步，或在 qBittorrent 核对文件")
                await qb.delete(str(target_hash), delete_files=delete_files)
            except DownloaderError as exc:
                if not force:
                    # 不能一声不吭地把记录删掉：qBittorrent 里的种子还在，会变成没人管的孤儿
                    raise HTTPException(
                        status_code=502,
                        detail=f"连不上 qBittorrent，没有删除：{exc}。等它恢复后再试；确实要丢掉记录可以强制删除",
                    ) from exc
        await db.execute("DELETE FROM download_tasks WHERE id = ?", (task_id,))
        await db.commit()
    finally:
        await db.close()
    return {"status": "deleted"}


class PlayInfoResponse(BaseModel):
    task_id: int
    filename: str
    stream_path: str


async def _get_playable_video(request: Request, task_id: int, episode: int | None):
    db = await connect(request.app.state.settings.db_path)
    try:
        app_settings = await read_app_settings(db)
        async with db.execute(
            """
            SELECT id, raw_title, episode, file_path, organized_path, status
            FROM download_tasks
            WHERE id = ?
            """,
            (task_id,),
        ) as cursor:
            row = await cursor.fetchone()
        async with db.execute(
            "SELECT episode, path FROM organized_videos WHERE task_id=? ORDER BY episode", (task_id,)
        ) as cur:
            videos = await cur.fetchall()
    finally:
        await db.close()
    if row is None:
        raise HTTPException(status_code=404, detail="下载任务不存在")
    if videos:
        match = next((v for v in videos if episode is None or int(v["episode"]) == episode), None)
        if match is None:
            raise HTTPException(404, "此任务没有对应剧集")
        row = {"organized_path": match["path"], "episode": match["episode"]}
    elif episode is not None and episode_key(row["episode"]) != str(episode):
        raise HTTPException(404, "此任务没有对应剧集")
    video_path = resolve_task_video(row, app_settings)
    if video_path is None:
        raise HTTPException(status_code=404, detail="找不到可播放的视频文件，可能还没下完或已被移走")
    return video_path


@router.get("/{task_id}/play-info", response_model=PlayInfoResponse, summary="获取外部播放器直连地址")
async def play_info(request: Request, task_id: int = Path(..., ge=1), episode: int | None = None) -> PlayInfoResponse:
    video_path = await _get_playable_video(request, task_id, episode)
    token = request.app.state.auth.issue_play_token(task_id)
    stream_path = f"/api/downloads/{task_id}/stream"
    params = {"play_token": token} if token else {}
    if episode is not None:
        params["episode"] = str(episode)
    if params:
        stream_path += "?" + urlencode(params)
    return PlayInfoResponse(task_id=task_id, filename=video_path.name, stream_path=stream_path)


@router.get("/{task_id}/stream", summary="原画视频流（支持 HTTP Range 拖动）")
async def stream_download(request: Request, task_id: int = Path(..., ge=1), episode: int | None = None) -> FileResponse:
    video_path = await _get_playable_video(request, task_id, episode)
    guessed, _ = mimetypes.guess_type(video_path.name)
    if not guessed and video_path.suffix.lower() == ".mkv":
        guessed = "video/x-matroska"
    return FileResponse(
        path=video_path,
        media_type=guessed or "application/octet-stream",
        filename=video_path.name,
    )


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
