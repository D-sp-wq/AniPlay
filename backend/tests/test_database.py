import pytest

from app.database import (
    MigrationError,
    connect,
    get_schema_version,
    init_db,
    list_migrations,
    split_statements,
)


async def _tables(db_path):
    db = await connect(db_path)
    try:
        async with db.execute("SELECT name FROM sqlite_master WHERE type = 'table'") as cur:
            return {row["name"] for row in await cur.fetchall()}
    finally:
        await db.close()


async def test_fresh_database_is_migrated_to_latest(tmp_path):
    db_path = tmp_path / "sub" / "aniplay.db"  # 目录不存在时应自动创建
    latest = list_migrations()[-1][0]

    version = await init_db(db_path)

    assert version == latest
    assert {"schema_version", "settings", "metadata_cache"} <= await _tables(db_path)


async def test_init_db_is_idempotent(tmp_path):
    db_path = tmp_path / "aniplay.db"
    first = await init_db(db_path)
    second = await init_db(db_path)
    assert first == second

    db = await connect(db_path)
    try:
        async with db.execute("SELECT COUNT(*) FROM schema_version") as cur:
            (rows,) = await cur.fetchone()
    finally:
        await db.close()
    assert rows == 1


async def test_only_new_migrations_run(tmp_path):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_a.sql").write_text("CREATE TABLE a (id INTEGER);", encoding="utf-8")
    db_path = tmp_path / "test.db"
    assert await init_db(db_path, migrations) == 1

    (migrations / "002_b.sql").write_text("CREATE TABLE b (id INTEGER);", encoding="utf-8")
    assert await init_db(db_path, migrations) == 2  # 001 不会重复执行，否则会报“表已存在”
    assert {"a", "b"} <= await _tables(db_path)


async def test_failed_migration_rolls_back(tmp_path):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_ok.sql").write_text("CREATE TABLE ok (id INTEGER);", encoding="utf-8")
    (migrations / "002_bad.sql").write_text(
        "CREATE TABLE half (id INTEGER);\nTHIS IS NOT SQL;", encoding="utf-8"
    )
    db_path = tmp_path / "test.db"

    with pytest.raises(MigrationError, match="002_bad.sql"):
        await init_db(db_path, migrations)

    db = await connect(db_path)
    try:
        assert await get_schema_version(db) == 1
    finally:
        await db.close()
    tables = await _tables(db_path)
    assert "ok" in tables
    assert "half" not in tables  # 出错脚本的前半部分也被回滚


def test_bad_migration_name_is_rejected(tmp_path):
    (tmp_path / "init.sql").write_text("", encoding="utf-8")
    with pytest.raises(MigrationError, match="命名"):
        list_migrations(tmp_path)


def test_duplicate_migration_version_is_rejected(tmp_path):
    (tmp_path / "001_a.sql").write_text("", encoding="utf-8")
    (tmp_path / "1_b.sql").write_text("", encoding="utf-8")
    with pytest.raises(MigrationError, match="重复"):
        list_migrations(tmp_path)


async def _version(db_path):
    db = await connect(db_path)
    try:
        return await get_schema_version(db)
    finally:
        await db.close()


@pytest.mark.parametrize(
    "bad_sql,message",
    [
        ("CREATE TABLE a (id INTEGER); /* 没闭合的注释", "不完整"),
        ("CREATE TABLE a (id INTEGER)", "不完整"),
        ("CREATE TABLE a (id INTEGER); COMMIT; CREATE TABLE b (id INTEGER);", "COMMIT"),
        ("BEGIN; CREATE TABLE a (id INTEGER);", "BEGIN"),
    ],
)
async def test_unsafe_migration_is_rejected_before_running(tmp_path, bad_sql, message):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_bad.sql").write_text(bad_sql, encoding="utf-8")
    db_path = tmp_path / "test.db"

    with pytest.raises(MigrationError, match=message):
        await init_db(db_path, migrations)

    assert await _version(db_path) == 0
    assert "a" not in await _tables(db_path)  # 一条语句都没执行


def test_split_handles_comments_strings_and_triggers():
    sql = """
    -- 注释里的分号; 不算
    CREATE TABLE t (name TEXT DEFAULT 'a;b'); /* 块注释; */
    CREATE TRIGGER trg AFTER INSERT ON t BEGIN
        UPDATE t SET name = 'x';
    END;
    """
    statements = split_statements(sql, "test.sql")
    assert len(statements) == 2
    assert statements[0].startswith("CREATE TABLE")
    assert statements[1].startswith("CREATE TRIGGER") and statements[1].endswith("END;")


async def test_trigger_migration_runs(tmp_path):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_trg.sql").write_text(
        "CREATE TABLE t (n INTEGER);\n"
        "CREATE TABLE log (n INTEGER);\n"
        "CREATE TRIGGER trg AFTER INSERT ON t BEGIN INSERT INTO log VALUES (new.n); END;\n",
        encoding="utf-8",
    )
    assert await init_db(tmp_path / "test.db", migrations) == 1


async def test_backup_failure_stops_migration(tmp_path, monkeypatch):
    from app import backup
    db = tmp_path / "data.db"
    (tmp_path / "001_start.sql").write_text("CREATE TABLE a (x);")
    await init_db(db, tmp_path)
    (tmp_path / "002_next.sql").write_text("ALTER TABLE a ADD COLUMN y;")
    with monkeypatch.context() as mp:
        mp.setattr(backup, "backup_database", lambda *args: None)
        with pytest.raises(MigrationError, match="备份失败"):
            await init_db(db, tmp_path)
    conn = await connect(db)
    try:
        assert await get_schema_version(conn) == 1
    finally:
        await conn.close()
    assert await init_db(db, tmp_path) == 2


async def test_upgrade_existing_v6_keeps_history_and_readable_backup(tmp_path):
    import sqlite3
    from app.backup import list_backups

    db = tmp_path / "example.db"
    for n, path in list_migrations():
        if n <= 6:
            (tmp_path / path.name).write_bytes(path.read_bytes())
    assert await init_db(db, tmp_path) == 6
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO subscriptions (bangumi_id,title,season,baseline_done) VALUES (1,'X',2,1)")
        conn.execute("INSERT INTO subscription_seen (subscription_id,resource_key,episode_key,title,kind) "
                     "VALUES (1,'k','8','X','downloaded')")
        conn.execute("INSERT INTO download_tasks (subscription_id,raw_title,episode,magnet_or_torrent,status) "
                     "VALUES (1,'X','08','url','organized')")
    for _ in range(2):
        assert await init_db(db) == list_migrations()[-1][0]
    [before] = list_backups(db)
    with sqlite3.connect(before) as old, sqlite3.connect(db) as new:
        assert old.execute("SELECT version FROM schema_version").fetchone() == (6,)
        assert old.execute("SELECT raw_title FROM download_tasks").fetchone() == ("X",)
        assert new.execute("SELECT season,start_episode FROM subscriptions").fetchone() == (2,8)
        assert new.execute("SELECT season FROM subscription_seen").fetchone() == (2,)
        assert new.execute("SELECT season,episode FROM task_episodes").fetchall() == [(2,"08")]
        assert new.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not new.execute("PRAGMA foreign_key_check").fetchall()
