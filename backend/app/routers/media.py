"""播放：把媒体库里整理好的某一集交给电脑上的播放器（如 IINA）。

流程：
1. 前端（已登录）请求 POST /api/media/{task_id}/play-link，拿到一个"播放地址"。
2. 前端把这个地址交给 IINA（iina://weblink?url=...），IINA 直接从这里读取视频，可以拖动进度条。

播放器没法带上访问口令，所以播放地址本身带一个签名，几个小时后失效；后端重启后也会失效（点一次播放就会生成新的）。
只能读取媒体库目录里的视频文件。
"""

import hashlib
import hmac
import re
import secrets
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.database import connect
from app.services.organizer import VIDEO_EXTENSIONS
from app.services.settings_store import read_app_settings

router = APIRouter(tags=["media"])

STREAM_PREFIX = "/media-stream/"
LINK_TTL_SECONDS = 12 * 60 * 60  # 播放地址 12 小时内有效，够看完一集还能暂停去吃个饭

_MEDIA_TYPES = {
    ".mkv": "video/x-matroska",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".ts": "video/mp2t",
    ".m2ts": "video/mp2t",
    ".wmv": "video/x-ms-wmv",
    ".flv": "video/x-flv",
}


class PlayLink(BaseModel):
    url: str  # 以 / 开头的地址，前端拼上后端地址后交给播放器
    filename: str


def _link_key(request: Request) -> bytes:
    """签名用的密钥：每次后端启动随机生成，只存在内存里。"""
    key = getattr(request.app.state, "media_link_key", None)
    if key is None:
        key = secrets.token_bytes(32)
        request.app.state.media_link_key = key
    return key


def _sign(key: bytes, task_id: int, expires: int) -> str:
    return hmac.new(key, f"play:{task_id}:{expires}".encode(), hashlib.sha256).hexdigest()[:32]


def find_episode_file(folder: Path, episode: str | None) -> Path | None:
    """在整理好的文件夹（如 .../Season 01）里找这一集的视频。

    文件按"番名 - S01E05.mkv"这样的规则命名；文件夹里只有一个视频时（比如剧场版）直接用它。
    """
    try:
        videos = sorted(
            p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS and not p.name.startswith(".")
        )
    except OSError:
        return None
    if episode:
        try:
            number = int(float(episode))
        except ValueError:
            number = None
        if number is not None:
            pattern = re.compile(rf"E0*{number}(?!\d)", re.IGNORECASE)
            matches = [p for p in videos if pattern.search(p.stem)]
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                return None  # 有好几个同集数的文件，不乱猜
    return videos[0] if len(videos) == 1 else None


async def _episode_file(request: Request, task_id: int) -> Path:
    db = await connect(request.app.state.settings.db_path)
    try:
        async with db.execute(
            "SELECT episode, organize_status, organized_path FROM download_tasks WHERE id = ?", (task_id,)
        ) as cur:
            row = await cur.fetchone()
        app_settings = await read_app_settings(db)
    finally:
        await db.close()
    if row is None:
        raise HTTPException(status_code=404, detail="找不到这个下载任务")
    if row["organize_status"] != "done" or not row["organized_path"]:
        raise HTTPException(status_code=409, detail="这一集还没整理进媒体库，整理好后才能播放")

    media_root = Path(app_settings.media_dir).resolve()
    folder = Path(row["organized_path"]).resolve()
    if not folder.is_relative_to(media_root):
        raise HTTPException(status_code=403, detail="只能播放媒体库里的文件")
    found = find_episode_file(folder, row["episode"])
    if found is None:
        raise HTTPException(
            status_code=404,
            detail="在媒体库里找不到这一集的视频文件，可能被移动或删除了。可以在下载页看看这一集的状态",
        )
    found = found.resolve()
    if not found.is_relative_to(media_root):
        raise HTTPException(status_code=403, detail="只能播放媒体库里的文件")
    return found


@router.post("/api/media/{task_id}/play-link", response_model=PlayLink, summary="生成某一集的播放地址（给 IINA 等播放器用）")
async def play_link(request: Request, task_id: int) -> PlayLink:
    path = await _episode_file(request, task_id)
    expires = int(time.time()) + LINK_TTL_SECONDS
    signature = _sign(_link_key(request), task_id, expires)
    # 地址最后带上文件名，播放器的标题栏会显示"番名 - S01E05"
    url = f"{STREAM_PREFIX}{task_id}/{expires}/{signature}/{quote(path.name)}"
    return PlayLink(url=url, filename=path.name)


@router.get(STREAM_PREFIX + "{task_id}/{expires}/{signature}/{filename}", include_in_schema=False)
async def stream(request: Request, task_id: int, expires: int, signature: str, filename: str) -> FileResponse:
    expected = _sign(_link_key(request), task_id, expires)
    if not hmac.compare_digest(expected, signature) or expires < time.time():
        raise HTTPException(status_code=403, detail="播放地址已失效，请回到 AniPlay 重新点播放")
    path = await _episode_file(request, task_id)
    # FileResponse 支持 Range 请求，播放器可以拖动进度条
    return FileResponse(path, media_type=_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream"))
