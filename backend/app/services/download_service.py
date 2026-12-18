"""推送下载：手动点“下载”和订阅自动下载共用同一段逻辑。

做三件事：按 info_hash 去重、把种子推给 qBittorrent、在数据库里记一条下载任务。
"""

import aiosqlite
import httpx

from app.services.downloaders import DownloaderError, QBittorrentDownloader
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


MAX_TORRENT_BYTES = 5 * 1024 * 1024


async def fetch_torrent_file(client: httpx.AsyncClient, url: str) -> bytes:
    """用 AniPlay 自己的网络（带代理）下载 .torrent 文件。失败抛 DownloaderError。"""
    try:
        resp = await client.get(url, timeout=30.0, follow_redirects=True)
        resp.raise_for_status()
    except httpx.TimeoutException as exc:
        raise DownloaderError("下载种子文件超时（资源站可能需要代理，请检查网络设置）") from exc
    except httpx.HTTPError as exc:
        raise DownloaderError(f"下载种子文件失败：{exc.__class__.__name__}（资源站可能连不上）") from exc
    content = resp.content
    if len(content) > MAX_TORRENT_BYTES or not content.startswith(b"d"):
        raise DownloaderError("资源站返回的不是有效的种子文件（链接可能已失效）")
    return content


async def push_download(
    db: aiosqlite.Connection,
    app_settings: AppSettingsInternal,
    *,
    http_client: httpx.AsyncClient | None = None,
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

    torrent_file: bytes | None = None
    if http_client is not None and target.lower().startswith(("http://", "https://")):
        torrent_file = await fetch_torrent_file(http_client, target)

    await build_qb(app_settings).add_torrent(
        target,
        save_path=app_settings.download_dir,
        upload_limit_kbps=app_settings.upload_limit_kbps,
        torrent_file=torrent_file,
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
