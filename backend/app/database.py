"""SQLite 连接与表结构升级。

升级机制（见 PLAN.md 第 4 节 `schema_version`）：
- `migrations/` 目录下放 `NNN_描述.sql` 脚本，NNN 是从 001 开始的版本号。
- 启动时读取数据库当前版本号，按顺序执行所有比它新的脚本。
- 每个脚本和版本号更新放在同一个事务里：脚本出错时整体回滚，数据库保持原样。
- 因此脚本里不能自己写 BEGIN / COMMIT 等事务语句，事务由这里统一管理。
"""

import asyncio
import logging
import re
import sqlite3
import sys
from pathlib import Path

import aiosqlite

logger = logging.getLogger(__name__)

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    MIGRATIONS_DIR = Path(sys._MEIPASS) / "app" / "migrations"
else:
    MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
_MIGRATION_NAME = re.compile(r"^(\d+)_[\w-]+\.sql$")
# 匹配开头的空白与注释（-- 单行注释、/* */ 块注释）
_LEADING_COMMENTS = re.compile(r"^(?:\s+|--[^\n]*(?:\n|$)|/\*.*?\*/)*", re.DOTALL)
# 会破坏“整个脚本一个事务”的语句
_TRANSACTION_KEYWORDS = {"BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE", "VACUUM"}


class MigrationError(RuntimeError):
    """升级脚本命名、内容或执行有问题。"""


async def connect(db_path: Path) -> aiosqlite.Connection:
    """打开数据库连接：查询结果可按列名访问，并开启外键约束。"""
    db = await aiosqlite.connect(db_path)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA foreign_keys = ON")
    # 后台任务和页面请求同时写库时，等一会儿而不是立刻报“database is locked”
    await db.execute("PRAGMA busy_timeout = 5000")
    return db


def list_migrations(migrations_dir: Path = MIGRATIONS_DIR) -> list[tuple[int, Path]]:
    """按版本号从小到大列出升级脚本。"""
    found: dict[int, Path] = {}
    for path in migrations_dir.glob("*.sql"):
        if path.name.startswith("."):
            continue  # macOS 打包时混进来的 ._xxx.sql 等隐藏文件
        match = _MIGRATION_NAME.match(path.name)
        if not match:
            raise MigrationError(f"升级脚本命名不符合 NNN_描述.sql 格式：{path.name}")
        version = int(match.group(1))
        if version in found:
            raise MigrationError(
                f"升级脚本版本号重复：{found[version].name} 和 {path.name}"
            )
        found[version] = path
    return sorted(found.items())


def _strip_leading_comments(text: str) -> str:
    return text[_LEADING_COMMENTS.match(text).end():]


def split_statements(sql: str, name: str) -> list[str]:
    """把脚本拆成一条条完整的 SQL 语句，并检查脚本是否合规。

    借助 sqlite3.complete_statement 判断语句是否完整，
    因此字符串里的分号、触发器里的 BEGIN ... END 都能正确处理。
    """
    statements: list[str] = []
    buffer = ""
    parts = sql.split(";")
    for index, part in enumerate(parts):
        buffer += part
        if index < len(parts) - 1:
            buffer += ";"
        if sqlite3.complete_statement(buffer):
            statement = _strip_leading_comments(buffer).strip()
            if statement and statement != ";":
                statements.append(statement)
            buffer = ""

    if _strip_leading_comments(buffer).strip():
        raise MigrationError(
            f"升级脚本 {name} 的最后一条语句不完整（可能缺少分号，或 /* 注释没有闭合）"
        )

    for statement in statements:
        keyword = re.match(r"[A-Za-z]*", statement).group(0).upper()
        if keyword in _TRANSACTION_KEYWORDS:
            raise MigrationError(
                f"升级脚本 {name} 不能包含 {keyword} 语句，事务由程序统一管理"
            )
    return statements


async def get_schema_version(db: aiosqlite.Connection) -> int:
    async with db.execute("SELECT version FROM schema_version") as cursor:
        row = await cursor.fetchone()
    return int(row[0]) if row else 0


async def _apply_migration(
    db: aiosqlite.Connection, version: int, name: str, statements: list[str]
) -> None:
    """在一个事务里执行一个脚本并更新版本号；任何一步出错都整体回滚。"""
    await db.execute("BEGIN")
    try:
        for statement in statements:
            await db.execute(statement)
        await db.execute("UPDATE schema_version SET version = ?", (version,))
        await db.commit()
    except Exception as exc:
        await db.rollback()
        raise MigrationError(f"升级脚本 {name} 执行失败：{exc}") from exc


async def init_db(db_path: Path, migrations_dir: Path = MIGRATIONS_DIR) -> int:
    """确保数据库存在并升级到最新版本，返回升级后的版本号。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    migrations = list_migrations(migrations_dir)

    db = await connect(db_path)
    try:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)"
        )
        async with db.execute("SELECT COUNT(*) FROM schema_version") as cursor:
            (count,) = await cursor.fetchone()
        if count == 0:
            await db.execute("INSERT INTO schema_version (version) VALUES (0)")
        await db.commit()

        current = await get_schema_version(db)
        # 先检查所有待执行脚本，有问题就一个都不执行
        pending = [
            (version, path.name, split_statements(path.read_text(encoding="utf-8"), path.name))
            for version, path in migrations
            if version > current
        ]
        if pending and current > 0:
            # 升级前先留一份：脚本出了问题（或升级后才发现不对）还能退回去
            from app.backup import backup_database

            saved = await asyncio.to_thread(backup_database, db_path, f"-before-v{pending[-1][0]}")
            if saved is None or not saved.is_file():
                raise MigrationError("升级前备份失败，数据库版本未改变。请检查备份目录权限和可用空间后重启。")
        for version, name, statements in pending:
            logger.info("执行数据库升级脚本 %s", name)
            await _apply_migration(db, version, name, statements)

        # 从数据库重新读取，确认版本号确实已保存
        return await get_schema_version(db)
    finally:
        await db.close()
