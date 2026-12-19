"""备份、迁移文件容错、日志、配置错误提示。"""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.backup import KEEP_BACKUPS, backup_database, backup_if_due, list_backups
from app.config import Settings
from app.database import init_db, list_migrations
from app.main import create_app


def make_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (x TEXT)")
    conn.execute("INSERT INTO t VALUES ('hello')")
    conn.commit()
    conn.close()


def test_backup_is_a_consistent_copy_and_old_ones_are_pruned(tmp_path):
    db = tmp_path / "aniplay.db"
    make_db(db)
    first = backup_database(db)
    assert first is not None
    copy = sqlite3.connect(first)
    assert copy.execute("SELECT x FROM t").fetchone() == ("hello",)
    copy.close()
    for i in range(KEEP_BACKUPS + 3):
        backup_database(db, f"-n{i}")
    assert len(list_backups(db)) == KEEP_BACKUPS
    assert backup_database(tmp_path / "missing.db") is None


def test_backup_if_due_does_not_repeat_within_a_day(tmp_path):
    db = tmp_path / "aniplay.db"
    make_db(db)
    assert backup_if_due(db) is not None
    assert backup_if_due(db) is None


@pytest.mark.asyncio
async def test_upgrade_takes_a_backup_first_but_a_fresh_install_does_not(tmp_path):
    fresh = tmp_path / "fresh" / "aniplay.db"
    await init_db(fresh)
    assert list_backups(fresh) == []  # 全新安装没有东西可备份

    # 用只有前 3 个升级脚本的目录建一个“旧版本”数据库，再升级到最新
    import shutil
    from app.database import MIGRATIONS_DIR

    old_scripts = tmp_path / "old_scripts"
    old_scripts.mkdir()
    for version, path in list_migrations(MIGRATIONS_DIR):
        if version <= 3:
            shutil.copy(path, old_scripts / path.name)
    old = tmp_path / "old" / "aniplay.db"
    await init_db(old, old_scripts)
    assert await init_db(old) >= 6
    [saved] = list_backups(old)
    assert "-before-v" in saved.name


def test_hidden_macos_files_in_migrations_are_ignored(tmp_path):
    (tmp_path / "001_init.sql").write_text("CREATE TABLE a (x);", encoding="utf-8")
    (tmp_path / "._001_init.sql").write_bytes(b"\x00\x05\x16\x07junk")
    assert [v for v, _ in list_migrations(tmp_path)] == [1]


def test_manual_backup_endpoint_and_status(tmp_path):
    app = create_app(Settings(_env_file=None, data_dir=tmp_path / "data", scheduler_enabled=False))
    with TestClient(app) as client:
        assert client.get("/api/status").json()["last_backup_at"] is None
        body = client.post("/api/backup").json()
        assert body["ok"] is True and body["file"].endswith("-manual.db")
        assert client.get("/api/status").json()["last_backup_at"].endswith("Z")


def test_bad_config_prints_which_setting_without_echoing_the_value(monkeypatch, capsys):
    from app import main

    monkeypatch.setenv("ANIPLAY_PASSCODE", "abc")  # 太短
    monkeypatch.setattr(main, "get_settings", lambda: Settings(_env_file=None))
    with pytest.raises(SystemExit) as exc:
        main.run()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "passcode" in err.lower() and "至少需要 6 个字符" in err
    assert "abc" not in err.replace("abcdefghijklmnopqrstuvwxyz", "")


def test_same_second_backups_are_independent(tmp_path, monkeypatch):
    from app import backup

    instant = backup.datetime.now(backup.timezone.utc)

    class Frozen(backup.datetime):
        @classmethod
        def now(cls, tz=None):
            return instant

    monkeypatch.setattr(backup, "datetime", Frozen)
    db = tmp_path / "aniplay.db"
    make_db(db)
    first = backup_database(db)
    with sqlite3.connect(db) as con:
        con.execute("INSERT INTO t VALUES ('next')")
    second = backup_database(db)
    assert first != second and set(list_backups(db)) == {first, second}
    for snapshot, n in [(first, 1), (second, 2)]:
        with sqlite3.connect(snapshot) as con:
            assert con.execute("SELECT COUNT(*) FROM t").fetchone()[0] == n
