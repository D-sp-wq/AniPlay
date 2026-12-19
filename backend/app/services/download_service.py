"""推送下载：手动点“下载”和订阅自动下载共用同一段逻辑。

做三件事：按 info_hash 去重、把种子推给 qBittorrent、在数据库里记一条下载任务。
"""

import asyncio
from datetime import datetime, timedelta, timezone
import aiosqlite
import httpx

from app.services.downloaders import DownloaderError, QBittorrentDownloader, TorrentRejected
from app.services.downloaders.qbittorrent import SubmissionUncertain
from app.services.settings_store import AppSettingsInternal
from app.services.net_safety import UnsafeUrl, ensure_public_http_url
from app.services.sources.base import extract_info_hash, normalize_info_hash


class InvalidDownloadTarget(ValueError):
    """推送的链接或哈希格式不对，message 可直接显示给用户。"""


class SubscriptionChanged(Exception):
    """检查期间订阅已暂停或规则有变化。"""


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
    """用 AniPlay 自己的网络（带代理）下载 .torrent 文件。失败抛 DownloaderError。

    只允许公网 http(s) 地址，重定向最多 3 次且每一跳都重新检查，下载超过上限就中止。
    """
    current = url
    try:
        for _ in range(4):
            try:
                current = ensure_public_http_url(current)
            except UnsafeUrl as exc:
                raise TorrentRejected(str(exc)) from exc
            async with client.stream("GET", current, timeout=30.0, follow_redirects=False) as resp:
                if resp.is_redirect and resp.headers.get("location"):
                    current = str(resp.url.join(resp.headers["location"]))
                    continue
                resp.raise_for_status()
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_TORRENT_BYTES:
                        raise TorrentRejected("资源站返回的文件太大，不像种子文件（链接可能已失效）")
                    chunks.append(chunk)
                content = b"".join(chunks)
            if not content.startswith(b"d"):
                raise TorrentRejected("资源站返回的不是有效的种子文件（链接可能已失效）")
            return content
        raise TorrentRejected("种子地址重定向次数太多")
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if 400 <= code < 500 and code not in (408, 429):
            # 链接本身失效（404 等）：换个时间再试也没用，按“被拒绝”处理，不阻塞后面的集数
            raise TorrentRejected(f"种子链接已失效（HTTP {code}）") from exc
        raise DownloaderError(f"资源站暂时不可用（HTTP {code}），稍后会重试") from exc
    except httpx.TimeoutException as exc:
        raise DownloaderError("下载种子文件超时（资源站可能需要代理，请检查网络设置）") from exc
    except httpx.HTTPError as exc:
        raise DownloaderError(f"下载种子文件失败：{exc.__class__.__name__}（资源站可能连不上）") from exc


def validate_target(target: str) -> str:
    """推送目标只能是一行 magnet 链接或 http(s) 地址（不能是本机路径，也不能夹带换行）。"""
    target = target.strip()
    if not target or "\n" in target or "\r" in target:
        raise InvalidDownloadTarget("下载链接不能为空，也不能有多行")
    lowered = target.lower()
    if lowered.startswith("magnet:?"):
        return target
    if lowered.startswith(("http://", "https://")):
        try:
            return ensure_public_http_url(target)
        except UnsafeUrl as exc:
            raise InvalidDownloadTarget(str(exc)) from exc
    raise InvalidDownloadTarget("下载链接必须是 magnet 磁力链接或 http(s) 种子地址")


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
    revision: int | None = None,
) -> int:
    """推送下载并记录任务，返回任务 id。

    已经下过返回 DuplicateDownload；qBittorrent 出错时抛出 DownloaderError（此时不会写数据库）。
    """
    target = validate_target(target)
    if info_hash and info_hash.strip():
        resolved_hash = normalize_info_hash(info_hash)
        if resolved_hash is None:
            raise InvalidDownloadTarget("info_hash 必须是 40 位十六进制（或 32 位 base32）")
    else:
        resolved_hash = extract_info_hash(magnet=target, torrent_url=target)
    if resolved_hash:
        async with db.execute(
            "SELECT id FROM download_tasks WHERE info_hash = ?", (resolved_hash,)
        ) as cursor:
            if await cursor.fetchone() is not None:
                raise DuplicateDownload(resolved_hash)

    torrent_file: bytes | None = None
    if http_client is not None and target.lower().startswith(("http://", "https://")):
        torrent_file = await fetch_torrent_file(http_client, target)

    if revision is not None:
        # 拉取种子文件可能很慢，在写任务前重新确认。
        await db.execute("BEGIN IMMEDIATE")
        async with db.execute(
            "SELECT 1 FROM subscriptions WHERE id=? AND enabled=1 AND revision=?",
            (subscription_id, revision),
        ) as cur:
            if await cur.fetchone() is None:
                await db.rollback()
                raise SubscriptionChanged

    # 先记下任务再交给下载器：万一中途崩溃，留下的是“没有种子的记录”（页面会提示失败），
    # 而不是“没人管的种子”（永远不会被整理）。下载器拒绝或出错时把记录撤掉。
    cursor = await db.execute(
        """
        INSERT INTO download_tasks (
            subscription_id, bangumi_id, raw_title, episode,
            magnet_or_torrent, info_hash, downloader, external_gid, status,
            show_title, season
        )
        VALUES (?, ?, ?, ?, ?, ?, 'qbittorrent', ?, 'downloading', ?, ?)
        ON CONFLICT(info_hash) DO NOTHING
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
    if cursor.rowcount == 0:
        await db.rollback()
        raise DuplicateDownload(resolved_hash)
    task_id = cursor.lastrowid
    await db.commit()
    try:
        await build_qb(app_settings).add_torrent(
            target,
            save_path=app_settings.download_dir,
            upload_limit_kbps=app_settings.upload_limit_kbps,
            torrent_file=torrent_file,
        )
    except (SubmissionUncertain, asyncio.CancelledError, TimeoutError):
        # 保留 hash，让下一次同步查询下载器。明确拒绝才撤销任务。
        await db.execute("UPDATE download_tasks SET error_message=? WHERE id=?",
                         ("等待下载器确认接收", task_id))
        await db.commit()
        raise
    except DownloaderError:
        await db.execute("DELETE FROM download_tasks WHERE id = ?", (task_id,))
        await db.commit()
        raise
    assert task_id is not None
    return task_id


# ---- qBittorrent 状态 → AniPlay 任务状态 ----

def map_qb_state(qb_state: str, progress: float) -> str:
    lowered = qb_state.lower()
    if lowered in ("error", "missingfiles", "unknown"):
        return "failed"
    if progress >= 1.0 or lowered in ("uploading", "stalledup", "queuedup", "forcedup", "pausedup", "stoppedup"):
        return "completed"
    if lowered in ("pauseddl", "stoppeddl"):
        return "paused"
    return "downloading"


_STALE_AFTER = timedelta(minutes=3)
STALE_MESSAGE = "qBittorrent 里找不到这个任务，可能添加失败了。请删除后重新下载"


def is_stale(created_at: object) -> bool:
    """任务创建超过几分钟了（数据库里的时间是 UTC）。"""
    try:
        created = datetime.strptime(str(created_at), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return datetime.now(timezone.utc) - created > _STALE_AFTER


async def sync_task_states(db, rows, torrents) -> None:
    """把 qBittorrent 里的进度/状态写回数据库（列表页是实时合并的，这里让别的页面也能读到真实数据）。"""
    by_hash = {t.gid: t for t in torrents if t.gid}
    for row in rows:
        target = str(row["external_gid"] or row["info_hash"] or "").lower()
        live = by_hash.get(target) if target else None
        if live is not None:
            status = map_qb_state(live.state, live.progress)
            message = (
                f"qBittorrent 报告出错（状态：{live.state}）。常见原因：下载目录不可写、磁盘已满或文件被移走"
                if status == "failed"
                else None
            )
            await db.execute(
                """
                UPDATE download_tasks
                SET status = ?, progress = ?, error_message = ?,
                    size_bytes = CASE WHEN ? > 0 THEN ? ELSE size_bytes END
                WHERE id = ? AND organize_status = 'pending'
                """,
                (status, live.progress, message, live.size_bytes, live.size_bytes, row["id"]),
            )
        elif (
            row["status"] == "downloading"
            and not row["organize_plan"]
            and is_stale(row["created_at"])
        ):
            await db.execute(
                "UPDATE download_tasks SET status = 'failed', error_message = ? "
                "WHERE id = ? AND status = 'downloading' AND organize_status = 'pending' AND organize_plan IS NULL",
                (STALE_MESSAGE, row["id"]),
            )
    await db.commit()
