"""数据库备份：订阅、下载记录和设置都在这一个文件里，坏了就全没了，所以定期留几份。

用 SQLite 自带的在线备份接口：服务运行中也能得到一致的副本，不会拷到写了一半的文件。
备份放在数据目录下的 backups/，只保留最近几份。
"""

import logging
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger("aniplay.backup")

KEEP_BACKUPS = 10
MIN_INTERVAL = timedelta(hours=20)  # 距离上一次备份不到这么久就不重复备份


def backups_dir(db_path: Path) -> Path:
    return db_path.parent / "backups"


def list_backups(db_path: Path) -> list[Path]:
    directory = backups_dir(db_path)
    if not directory.is_dir():
        return []
    return sorted(directory.glob("aniplay-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)


def last_backup_time(db_path: Path) -> datetime | None:
    files = list_backups(db_path)
    if not files:
        return None
    return datetime.fromtimestamp(files[0].stat().st_mtime, tz=timezone.utc)


def backup_database(db_path: Path, tag: str = "") -> Path | None:
    """立刻备份一份，返回备份文件路径；数据库还不存在时返回 None。出错只记日志，不抛出。"""
    if not db_path.is_file():
        return None
    directory = backups_dir(db_path)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = directory / f"aniplay-{stamp}-{uuid.uuid4().hex}{tag}.db"
    part = target.with_suffix(".db.part")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        source = sqlite3.connect(db_path, timeout=10)
        try:
            dest = sqlite3.connect(part)
            try:
                source.backup(dest)
            finally:
                dest.close()
        finally:
            source.close()
        part.replace(target)
    except (OSError, sqlite3.Error):
        logger.exception("数据库备份失败")
        part.unlink(missing_ok=True)
        return None
    for old in list_backups(db_path)[KEEP_BACKUPS:]:
        try:
            old.unlink()
        except OSError:
            pass
    logger.info("数据库已备份：%s", target.name)
    return target


def backup_if_due(db_path: Path) -> Path | None:
    last = last_backup_time(db_path)
    if last is not None and datetime.now(timezone.utc) - last < MIN_INTERVAL:
        return None
    return backup_database(db_path)
