"""整理流程编排：把“下载器 + 数据库 + 文件整理”串起来。

单个任务的流程（对应 PLAN.md 4.5 节“下载完成即停止做种”）：
1. 向 qBittorrent 确认下载已完成，记下文件位置（写进数据库，之后失败也能重试）；
2. 生成整理计划（此时还没动任何文件，计划不合格就直接报失败）；
3. 从 qBittorrent 删除种子但保留文件（停止做种）；
4. 改名并移动到 <媒体库>/<番名>/Season NN/；
5. 记录结果。失败时原文件保留在原处，页面上可手动重试。
"""

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.database import connect
from app.services import download_service
from app.services.events import record_event
from app.services.jellyfin import JellyfinClient, notify_library_changed
from app.services.downloaders import DownloaderError, TorrentStatus
from app.services.organizer import (
    OrganizeError,
    Plan,
    build_plan,
    execute_plan,
    remove_empty_dirs,
)
from app.services.parser import parse_title
from app.services.settings_store import AppSettingsInternal, read_app_settings

logger = logging.getLogger("aniplay.organize")

# qBittorrent 还在校验、移动文件时，不能碰
_BUSY_STATES = frozenset(
    {"checkingup", "checkingdl", "checkingresumedata", "moving", "allocating", "metadl", "forcedmetadl"}
)
_BAD_STATES = frozenset({"error", "missingfiles", "unknown"})


@dataclass
class OrganizeOutcome:
    status: str  # done / failed / not_ready / already_done
    message: str
    moved: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


class TaskNotFound(Exception):
    pass


def is_download_finished(torrent: TorrentStatus) -> bool:
    state = torrent.state.lower()
    return torrent.progress >= 1.0 and state not in _BUSY_STATES and state not in _BAD_STATES


def _source_of(torrent: TorrentStatus) -> str:
    if torrent.content_path:
        return torrent.content_path
    if torrent.save_path and torrent.name:
        return str(Path(torrent.save_path) / torrent.name)
    return ""


async def organize_task(app: Any, task_id: int) -> OrganizeOutcome:
    """整理一个下载任务。同一时间只会有一个整理在运行（定时任务和手动点击不会撞车）。"""
    async with app.state.organize_lock:
        return await _organize_task_locked(app, task_id)


async def _organize_task_locked(app: Any, task_id: int) -> OrganizeOutcome:
    db_path = app.state.settings.db_path
    db = await connect(db_path)
    try:
        async with db.execute(
            """
            SELECT t.id, t.raw_title, t.episode, t.info_hash, t.external_gid, t.status,
                   t.file_path, t.show_title, t.season, t.organize_status, t.organize_plan, t.qb_added_on,
                   s.title AS sub_title, s.season AS sub_season
            FROM download_tasks t
            LEFT JOIN subscriptions s ON s.id = t.subscription_id
            WHERE t.id = ?
            """,
            (task_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            raise TaskNotFound(task_id)
        if row["organize_status"] == "done":
            return OrganizeOutcome("already_done", "这个任务已经整理过了")

        app_settings = await read_app_settings(db)
        qb = download_service.build_qb(app_settings)
        target_hash = str(row["external_gid"] or row["info_hash"] or "").lower()

        # 上次整理到一半被打断（崩溃/重启）：种子已经删了，但留下了“整理清单”，直接按清单做完
        journal: Plan | None = None
        if row["organize_plan"]:
            try:
                journal = Plan.from_json(row["organize_plan"])
            except (ValueError, KeyError, TypeError):
                return await _fail(db, task_id, "整理清单损坏，请手动核对文件")

        # 1. 向 qBittorrent 确认下载状态
        live: TorrentStatus | None = None
        qb_error: str | None = None
        try:
            torrents = await qb.list_torrents()
            live = next((t for t in torrents if t.gid == target_hash), None) if target_hash else None
        except DownloaderError as exc:
            qb_error = str(exc)

        if live is not None:
            if row["qb_added_on"] and row["qb_added_on"] != live.added_on:
                return await _fail(db, task_id, "下载器中的任务已被重新添加，请手动核对")
            if not is_download_finished(live):
                return OrganizeOutcome("not_ready", "下载还没有完成，完成后会自动整理")
            source_text = _source_of(live)
        elif journal is not None:
            if qb_error is not None:
                # 清单说种子已经停止做种了，但连不上 qB 没法确认，宁可等一等也不搬文件
                return OrganizeOutcome("failed", f"连不上 qBittorrent，暂时无法继续整理：{qb_error}")
            source_text = row["file_path"] or ""
        else:
            if qb_error is not None:
                # 连不上时不能确定种子是否还在做种，不冒险移动文件
                return OrganizeOutcome("failed", f"连不上 qBittorrent，暂时无法整理：{qb_error}")
            # qBittorrent 里已经没有这个任务（比如上次整理到一半失败），用记录下来的位置重试
            source_text = row["file_path"] or ""
            if not source_text:
                return await _fail(
                    db, task_id, "qBittorrent 里已经没有这个任务，也没有记录文件位置，请手动处理文件"
                )

        parsed = parse_title(str(row["raw_title"]))
        show_title = (
            (row["show_title"] or "").strip()
            or (row["sub_title"] or "").strip()
            or parsed.title
        )
        season = int(row["season"] or row["sub_season"] or parsed.season or 1)
        task_episode = row["episode"]
        if task_episode in ("后篇", "後篇", "下集"):
            async with db.execute(
                """SELECT 1 FROM download_tasks WHERE show_title=? AND COALESCE(season,1)=?
                   AND (episode IN ('中篇','中集') OR raw_title LIKE '%中篇%' OR raw_title LIKE '%中集%')""",
                (show_title, season),
            ) as cur:
                if await cur.fetchone():
                    task_episode = "03"
        source = Path(source_text) if source_text else Path()
        media_dir = Path(app_settings.media_dir)
        download_dir = Path(app_settings.download_dir)

        finished = live is not None or journal is not None
        if source_text:
            await db.execute(
                "UPDATE download_tasks SET file_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (str(source), task_id),
            )
            await db.commit()

        try:
            # 2. 先生成计划：不合格就在这里停下，种子和文件都原封不动
            if journal is not None:
                if not journal.moves or any(not move.digest for move in journal.moves):
                    return await _fail(db, task_id, "旧整理清单缺少校验值，请手动核对文件")
                plan = journal
            else:
                only_files: list[Path] | None = None
                if not source_text or live is None:
                    return await _fail(db, task_id, "无法核实文件归属，已停止整理")
                if not source.is_file():
                    try:
                        names = await qb.list_files(live.gid)
                    except DownloaderError as exc:
                        return await _fail(db, task_id, f"查询文件清单失败，请重试：{exc}", finished=True)
                    base = Path(live.save_path) if live.save_path else source.parent
                    only_files = [base / name for name in names]
                    if not only_files or any(
                        not path.resolve().is_relative_to(source.resolve()) or path.is_symlink()
                        for path in only_files
                    ):
                        return await _fail(db, task_id, "文件清单为空或路径不属于此任务", finished=True)
                try:
                    plan = await asyncio.to_thread(
                        build_plan,
                        source,
                        media_dir,
                        show_title,
                        season,
                        task_episode,
                        app_settings.rename_template,
                        only_files,
                        download_dir,
                    )
                except OrganizeError as exc:
                    return await _fail(db, task_id, str(exc), finished=finished, live=live)

                # 记下整理清单，再停止做种：之后无论哪一步被打断，都能接着做完
                await db.execute(
                    "UPDATE download_tasks SET organize_plan = ? WHERE id = ?",
                    (plan.to_json(), task_id),
                )
                await db.commit()

            # 3. 停止做种：删除种子但保留文件
            if live is not None:
                try:
                    await qb.delete(live.gid, delete_files=False)
                except DownloaderError as exc:
                    # 文件一个都没动：清单作废，下次重试会重新生成（否则会带着过期的清单卡住）
                    await db.execute("UPDATE download_tasks SET organize_plan = NULL WHERE id = ?", (task_id,))
                    await db.commit()
                    return await _fail(
                        db, task_id, f"停止做种失败，文件没有动：{exc}", finished=True, live=live
                    )

            # 4. 改名并移动（可以安全地重复执行）
            try:
                done = await asyncio.to_thread(execute_plan, plan)
            except OrganizeError as exc:
                return await _fail(db, task_id, str(exc), finished=True, live=live)

            if source_text:
                await asyncio.to_thread(remove_empty_dirs, source, download_dir)
        except Exception as exc:  # noqa: BLE001 — 任何意外都要让页面看到原因，而不是卡在“等待整理”
            logger.exception("整理任务 %d 时出现意外错误", task_id)
            return await _fail(
                db, task_id, f"整理时出现意外错误：{exc}（文件没有丢，可以稍后重试）", finished=finished, live=live
            )

        # 5. 记录结果
        organized_dir = str(done[0].parent) if done else str(media_dir)
        notes = list(plan.skipped)
        # 通知 Jellyfin 扫描新文件（没设置 Jellyfin 时什么也不做；失败不影响整理结果）
        jellyfin_error = await notify_library_changed(
            JellyfinClient(app_settings.jellyfin_url, app_settings.jellyfin_api_key)
        )
        if jellyfin_error:
            notes.append(f"通知 Jellyfin 刷新失败：{jellyfin_error}（可以在设置页点“立即扫描媒体库”）")
        await db.executemany(
            "INSERT INTO organized_videos(task_id,episode,path) VALUES (?,?,?)",
            [(task_id, f"{move.episode:02d}", str(move.dst)) for move in plan.moves
             if move.kind == "video" and move.episode is not None],
        )
        await db.execute(
            """
            UPDATE download_tasks
            SET status = 'organized', progress = 1.0, organize_status = 'done',
                organize_error = NULL, organized_path = ?, show_title = ?, season = ?,
                organize_plan = NULL, organize_note = ?,
                size_bytes = CASE WHEN ? > 0 THEN ? ELSE size_bytes END,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                organized_dir,
                show_title,
                season,
                "\n".join(notes) or None,
                live.size_bytes if live else 0,
                live.size_bytes if live else 0,
                task_id,
            ),
        )
        await db.commit()
        logger.info("整理完成：任务 %d → %s", task_id, organized_dir)
        await _log_task_event(
            db, task_id, "已整理进媒体库" + (f"（{len(plan.skipped)} 个文件被跳过）" if plan.skipped else ""),
            "warn" if plan.skipped or jellyfin_error else "info",
        )
        message = f"已整理到 {organized_dir}"
        if jellyfin_error:
            message += f"（通知 Jellyfin 刷新失败：{jellyfin_error}）"
        return OrganizeOutcome(
            "done",
            message,
            moved=[str(path) for path in done],
            skipped=plan.skipped,
        )
    finally:
        await db.close()


async def _log_task_event(db: Any, task_id: int, message: str, level: str) -> None:
    async with db.execute(
        "SELECT show_title, raw_title, episode, bangumi_id, subscription_id FROM download_tasks WHERE id = ?",
        (task_id,),
    ) as cur:
        row = await cur.fetchone()
    if row is None:
        return
    name = row["show_title"] or row["raw_title"]
    label = f" 第 {row['episode']} 集" if row["episode"] else ""
    await record_event(
        db, "organize", f"《{name}》{label}：{message}", level=level,
        task_id=task_id, bangumi_id=row["bangumi_id"], subscription_id=row["subscription_id"],
    )


async def _fail(
    db: Any,
    task_id: int,
    message: str,
    *,
    finished: bool = False,
    live: TorrentStatus | None = None,
) -> OrganizeOutcome:
    """记录整理失败。下载其实已经完成时，也把任务状态改成“已完成”，避免页面一直显示“下载中”。"""
    logger.warning("整理失败：任务 %d：%s", task_id, message)
    if finished:
        await db.execute(
            """
            UPDATE download_tasks
            SET status = 'completed', progress = 1.0, organize_status = 'failed',
                organize_error = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (message, task_id),
        )
    else:
        await db.execute(
            """
            UPDATE download_tasks
            SET organize_status = 'failed', organize_error = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (message, task_id),
        )
    await db.commit()
    await _log_task_event(db, task_id, f"整理失败：{message}", "error")
    return OrganizeOutcome("failed", message)


async def auto_organize_job(app: Any) -> None:
    """定时任务：同步下载进度，并把已经下载完成、还没整理的任务整理掉。出错只记日志，不会让服务崩溃。"""
    try:
        db = await connect(app.state.settings.db_path)
        try:
            app_settings = await read_app_settings(db)
            async with db.execute(
                """
                SELECT id, info_hash, external_gid, organize_plan, status, created_at
                FROM download_tasks
                WHERE organize_status = 'pending' AND downloader = 'qbittorrent'
                """
            ) as cursor:
                pending = await cursor.fetchall()
            if not pending:
                return
            try:
                torrents = await download_service.build_qb(app_settings).list_torrents()
            except DownloaderError as exc:
                logger.info("自动整理：连不上 qBittorrent，下次再试（%s）", exc)
                return
            # 把 qBittorrent 里的进度/状态写回数据库，状态页和番剧进度页看到的才是真实情况
            await download_service.sync_task_states(db, pending, torrents)
            if not app_settings.auto_organize:
                return
        finally:
            await db.close()
        finished_hashes = {t.gid for t in torrents if is_download_finished(t)}

        for row in pending:
            target_hash = str(row["external_gid"] or row["info_hash"] or "").lower()
            # 有整理清单说明上次整理到一半被打断了（种子已删），直接接着做完
            if row["organize_plan"] or (target_hash and target_hash in finished_hashes):
                outcome = await organize_task(app, int(row["id"]))
                logger.info("自动整理：任务 %d：%s %s", row["id"], outcome.status, outcome.message)
    except Exception:  # noqa: BLE001 — 后台任务不能因为一次意外而停掉
        logger.exception("自动整理出现意外错误")
