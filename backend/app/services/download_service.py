"""推送下载：手动点“下载”和订阅自动下载共用同一段逻辑。

做三件事：按 info_hash 去重、把种子推给 qBittorrent、在数据库里记一条下载任务。
"""

import aiosqlite

from app.services.downloaders import QBittorrentDownloader
from app.services.settings_store import AppSettingsInternal
from app.services.sources.base import extract_info_hash


class DuplicateDownload(Exception):
    """这个资源已经在下载列表里了。"""


def build_qb(app_settings: AppSettingsInternal) -> QBittorrentDownloader:
    return QBittorrentDownloader(
        base_url=app_settings.qb_url,
        username=app_settings.qb_username,
        password=app_settings.qb_password,
    )


async def push_download(
    db: aiosqlite.Connection,
    app_settings: AppSettingsInternal,
    *,
    raw_title: str,
    target: str,
    bangumi_id: int | None = None,
    episode: str | None = None,
    info_hash: str | None = None,
    subscription_id: int | None = None,
    show_title: str | None = None,
    season: int | None = None,
) -> int:
    """推送下载并记录任务，返回任务 id。

    已经下过返回 DuplicateDownload；qBittorrent 出错时抛出 DownloaderError（此时不会写数据库）。
    """
    target = target.strip()
    resolved_hash = (
        info_hash.strip().lower()
        if info_hash and info_hash.strip()
        else extract_info_hash(magnet=target, torrent_url=target)
    )
    if resolved_hash:
        async with db.execute(
            "SELECT id FROM download_tasks WHERE info_hash = ?", (resolved_hash,)
        ) as cursor:
            if await cursor.fetchone() is not None:
                raise DuplicateDownload(resolved_hash)

    await build_qb(app_settings).add_torrent(
        target,
        save_path=app_settings.download_dir,
        upload_limit_kbps=app_settings.upload_limit_kbps,
    )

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
            subscription_id,
            bangumi_id,
            raw_title.strip(),
            episode,
            target,
            resolved_hash,
            resolved_hash,
            (show_title or "").strip() or None,
            season,
        ),
    )
    task_id = cursor.lastrowid
    await db.commit()
    assert task_id is not None
    return task_id
