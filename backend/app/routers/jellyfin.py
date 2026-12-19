"""Jellyfin 联动接口：连接状态、媒体库检查 / 创建 / 移除、手动刷新。"""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.database import connect
from app.services.jellyfin import (
    JellyfinClient,
    JellyfinError,
    path_covers,
    path_inside,
)
from app.services.settings_store import read_app_settings

router = APIRouter(prefix="/api/jellyfin", tags=["jellyfin"])

LIBRARY_NAME = "Anime"


class LibraryInfo(BaseModel):
    name: str
    paths: list[str]
    covers_media_dir: bool  # 这个媒体库已经包含了 AniPlay 整理的目录
    inside_download_dir: bool  # 这个媒体库指向下载目录：会把没整理的文件也列出来


class JellyfinStatus(BaseModel):
    configured: bool
    connected: bool
    message: str
    server: str | None = None
    media_dir: str
    download_dir: str
    libraries: list[LibraryInfo] = []
    media_library_ready: bool = False  # 已经有媒体库包含 media_dir


async def _client_and_settings(request: Request):
    db = await connect(request.app.state.settings.db_path)
    try:
        app_settings = await read_app_settings(db)
    finally:
        await db.close()
    return JellyfinClient(app_settings.jellyfin_url, app_settings.jellyfin_api_key), app_settings


@router.get("/status", response_model=JellyfinStatus, summary="Jellyfin 连接状态与媒体库检查")
async def status(request: Request) -> JellyfinStatus:
    client, cfg = await _client_and_settings(request)
    base = {"media_dir": cfg.media_dir, "download_dir": cfg.download_dir}
    if not client.configured:
        return JellyfinStatus(
            configured=False, connected=False, message="还没有设置 Jellyfin API 密钥", **base
        )
    try:
        server = await client.test_connection()
        libraries = await client.list_libraries()
    except JellyfinError as exc:
        return JellyfinStatus(configured=True, connected=False, message=str(exc), **base)

    infos = [
        LibraryInfo(
            name=lib.name,
            paths=lib.paths,
            covers_media_dir=any(path_covers(p, cfg.media_dir) for p in lib.paths),
            inside_download_dir=bool(lib.paths) and all(path_inside(p, cfg.download_dir) for p in lib.paths),
        )
        for lib in libraries
    ]
    return JellyfinStatus(
        configured=True,
        connected=True,
        message=f"连接成功：{server}",
        server=server,
        libraries=infos,
        media_library_ready=any(i.covers_media_dir for i in infos),
        **base,
    )


class ActionResult(BaseModel):
    ok: bool = True
    message: str


@router.post("/library", response_model=ActionResult, summary="创建 Anime 媒体库（指向媒体库目录）")
async def create_library(request: Request) -> ActionResult:
    client, cfg = await _client_and_settings(request)
    try:
        libraries = await client.list_libraries()
        if any(path_covers(p, cfg.media_dir) for lib in libraries for p in lib.paths):
            return ActionResult(message="已经有媒体库包含这个目录，不需要再创建")
        if any(lib.name == LIBRARY_NAME for lib in libraries):
            raise HTTPException(
                status_code=409,
                detail=f"已经有一个叫 {LIBRARY_NAME} 的媒体库但它不包含 {cfg.media_dir}，请在 Jellyfin 里检查它的文件夹",
            )
        await client.create_library(LIBRARY_NAME, cfg.media_dir)
    except JellyfinError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return ActionResult(message=f"已创建媒体库 {LIBRARY_NAME}（{cfg.media_dir}），Jellyfin 正在扫描")


class RemoveLibraryRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)


@router.post("/library/remove", response_model=ActionResult, summary="移除指向下载目录的媒体库（不删文件）")
async def remove_library(request: Request, body: RemoveLibraryRequest) -> ActionResult:
    client, cfg = await _client_and_settings(request)
    try:
        libraries = await client.list_libraries()
        target = next((lib for lib in libraries if lib.name == body.name), None)
        if target is None:
            raise HTTPException(status_code=404, detail="没有找到这个媒体库")
        # 只允许移除指向下载目录的媒体库，不让这个接口误删用户的其他媒体库
        if not target.paths or not all(path_inside(p, cfg.download_dir) for p in target.paths) or any(
            path_covers(p, cfg.media_dir) for p in target.paths
        ):
            raise HTTPException(status_code=400, detail="只能移除指向下载目录的媒体库")
        await client.remove_library(body.name)
    except JellyfinError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return ActionResult(message=f"已移除媒体库 {body.name}（磁盘上的文件没有动）")


@router.post("/refresh", response_model=ActionResult, summary="立即让 Jellyfin 扫描媒体库")
async def refresh(request: Request) -> ActionResult:
    client, _ = await _client_and_settings(request)
    try:
        await client.refresh()
    except JellyfinError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return ActionResult(message="已通知 Jellyfin 开始扫描")
