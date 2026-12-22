"""视频播放文件解析：根据下载任务记录定位媒体库或下载目录中的可播放视频文件。"""

from pathlib import Path
from typing import Any

from app.services.organizer import VIDEO_EXTENSIONS, _part_episode_number, episode_number
from app.services.parser import parse_title

# 直接写明类型：各系统自带的类型表不一样（手机上的 Alpine 不认识 mkv）
VIDEO_MEDIA_TYPES = {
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


def _is_within_allowed(path: Path, roots: tuple[Path, ...]) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    for root in roots:
        if resolved == root or root in resolved.parents:
            return True
    return False


def _expected_episode(row: Any) -> int | None:
    raw_ep = row["episode"] if "episode" in row.keys() else None
    raw_title = row["raw_title"] if "raw_title" in row.keys() else None
    ep = episode_number(raw_ep)
    if ep is None:
        ep = _part_episode_number(raw_ep)
    if ep is None and raw_title:
        parsed_ep = parse_title(str(raw_title)).episode
        ep = episode_number(parsed_ep)
        if ep is None:
            ep = _part_episode_number(str(raw_title))
    return ep


def _collect_videos(directory: Path) -> list[Path]:
    try:
        return sorted(
            p for p in directory.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
        )
    except OSError:
        return []


def _match_video_in_list(videos: list[Path], expected_ep: int | None, *, allow_movie_fallback: bool = False) -> Path | None:
    if not videos:
        return None
    if len(videos) == 1 and expected_ep is None:
        return videos[0]
    target_ep = expected_ep if expected_ep is not None else (1 if allow_movie_fallback else None)
    if target_ep is not None:
        has_middle = any(_part_episode_number(v.stem) == 2 for v in videos)
        for video in videos:
            parsed_ep = parse_title(video.stem).episode
            ep = episode_number(parsed_ep)
            if ep is None:
                ep = _part_episode_number(video.stem, has_middle=has_middle)
            if ep == target_ep:
                return video
    return None


def resolve_task_video(row: Any, app_settings: Any) -> Path | None:
    """定位任务对应的本地视频文件；不在允许目录内或无法确定时返回 None。"""
    media_root = Path(app_settings.media_dir).resolve()
    download_root = Path(app_settings.download_dir).resolve()
    roots = (media_root, download_root)
    expected_ep = _expected_episode(row)

    organized_text = (row["organized_path"] or "").strip() if "organized_path" in row.keys() else ""
    if organized_text:
        org_path = Path(organized_text)
        if _is_within_allowed(org_path, roots):
            if org_path.is_file() and org_path.suffix.lower() in VIDEO_EXTENSIONS:
                return org_path.resolve()
            if org_path.is_dir():
                matched = _match_video_in_list(_collect_videos(org_path), expected_ep, allow_movie_fallback=True)
                if matched is not None and _is_within_allowed(matched, roots):
                    return matched.resolve()

    file_text = (row["file_path"] or "").strip() if "file_path" in row.keys() else ""
    if file_text:
        dl_path = Path(file_text)
        if _is_within_allowed(dl_path, roots):
            if dl_path.is_file() and dl_path.suffix.lower() in VIDEO_EXTENSIONS:
                return dl_path.resolve()
            if dl_path.is_dir():
                matched = _match_video_in_list(_collect_videos(dl_path), expected_ep, allow_movie_fallback=False)
                if matched is not None and _is_within_allowed(matched, roots):
                    return matched.resolve()

    return None
