import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers import downloads as downloads_router
from app.services import organize_service
from app.services.downloaders import DownloaderError, TorrentStatus

HASH = "a" * 40


class FakeQB:
    """假的 qBittorrent：记录调用顺序，不做任何网络请求。"""

    def __init__(self, events: list, torrents: list[TorrentStatus] | None = None):
        self.events = events
        self.torrents = torrents or []
        self.unreachable = False
        self.fail_delete = False

    async def list_torrents(self, category: str = "aniplay"):
        if self.unreachable:
            raise DownloaderError("无法连接 qBittorrent")
        return list(self.torrents)

    async def delete(self, hashes: str, delete_files: bool = False):
        self.events.append(("delete", hashes, delete_files))
        if self.fail_delete:
            raise DownloaderError("qBittorrent 删除失败")
        self.torrents = [t for t in self.torrents if t.gid != hashes]

    async def add_torrent(self, magnet_or_torrent, save_path="", upload_limit_kbps=0):
        self.events.append(("add", magnet_or_torrent, save_path))


def torrent(content_path: Path, *, progress=1.0, state="pausedUP", size=1234) -> TorrentStatus:
    return TorrentStatus(
        gid=HASH,
        name=content_path.name,
        state=state,
        progress=progress,
        size_bytes=size,
        save_path=str(content_path.parent),
        content_path=str(content_path),
        category="aniplay",
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    events: list = []
    qb = FakeQB(events)
    monkeypatch.setattr(organize_service, "_build_qb", lambda _settings: qb)
    monkeypatch.setattr(downloads_router, "_build_qb", lambda _settings: qb)

    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    app = create_app(settings)
    with TestClient(app) as client:
        media = tmp_path / "Anime"
        resp = client.put("/api/settings", json={"media_dir": str(media), "download_dir": str(tmp_path / "dl")})
        assert resp.status_code == 200
        yield type(
            "Env",
            (),
            {
                "app": app,
                "client": client,
                "qb": qb,
                "events": events,
                "media": media,
                "dl": tmp_path / "dl",
                "db": settings.db_path,
            },
        )


def add_task(env, *, raw_title="[G] 某番 - 05 [1080p].mkv", episode="05", **extra) -> int:
    columns = {
        "raw_title": raw_title,
        "episode": episode,
        "magnet_or_torrent": "magnet:?xt=urn:btih:" + HASH,
        "info_hash": HASH,
        "external_gid": HASH,
        "status": "downloading",
    }
    columns.update(extra)
    with sqlite3.connect(env.db) as conn:
        cur = conn.execute(
            f"INSERT INTO download_tasks ({','.join(columns)}) VALUES ({','.join('?' * len(columns))})",
            list(columns.values()),
        )
        return cur.lastrowid


def row(env, task_id: int) -> sqlite3.Row:
    with sqlite3.connect(env.db) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute("SELECT * FROM download_tasks WHERE id = ?", (task_id,)).fetchone()


def make_download(env, name="[G] 某番 - 05 [1080p].mkv") -> Path:
    path = env.dl / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")
    return path


def test_finished_download_is_organized_after_stopping_seeding(env):
    src = make_download(env)
    env.qb.torrents = [torrent(src)]
    task_id = add_task(env, show_title="某番", season=1)

    resp = env.client.post(f"/api/downloads/{task_id}/organize")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "done"
    dst = env.media / "某番" / "Season 01" / "某番 - S01E05.mkv"
    assert body["moved"] == [str(dst)]
    assert dst.read_bytes() == b"video"
    assert not src.exists()
    # 先停止做种（删种子但保留文件），不能带着文件一起删
    assert env.events == [("delete", HASH, False)]

    saved = row(env, task_id)
    assert saved["status"] == "organized"
    assert saved["organize_status"] == "done"
    assert saved["organized_path"] == str(dst.parent)
    assert saved["organize_error"] is None

    listed = env.client.get("/api/downloads").json()["items"][0]
    assert listed["status"] == "organized"
    assert listed["organize_status"] == "done"
    assert listed["organized_path"] == str(dst.parent)

    # 再点一次不会重复整理
    again = env.client.post(f"/api/downloads/{task_id}/organize").json()
    assert again["status"] == "already_done"
    assert env.events == [("delete", HASH, False)]


def test_unfinished_download_is_left_alone(env):
    src = make_download(env)
    env.qb.torrents = [torrent(src, progress=0.4, state="downloading")]
    task_id = add_task(env)

    body = env.client.post(f"/api/downloads/{task_id}/organize").json()

    assert body["status"] == "not_ready"
    assert env.events == []
    assert src.exists()
    assert row(env, task_id)["organize_status"] == "pending"


def test_torrent_still_checking_files_is_not_touched(env):
    src = make_download(env)
    env.qb.torrents = [torrent(src, progress=1.0, state="checkingUP")]
    task_id = add_task(env)

    assert env.client.post(f"/api/downloads/{task_id}/organize").json()["status"] == "not_ready"
    assert env.events == []


def test_bad_plan_keeps_torrent_and_files(env):
    src = make_download(env, "notes.txt")
    env.qb.torrents = [torrent(src)]
    task_id = add_task(env, raw_title="whatever", episode=None)

    body = env.client.post(f"/api/downloads/{task_id}/organize").json()

    assert body["status"] == "failed"
    assert "没有可以整理的视频" in body["message"]
    assert env.events == []  # 计划不合格时不能删种子
    assert src.exists()
    saved = row(env, task_id)
    assert saved["organize_status"] == "failed"
    assert "没有可以整理的视频" in saved["organize_error"]
    assert saved["status"] == "completed"  # 下载本身已经完成，不再显示“下载中”


def test_failure_to_stop_seeding_leaves_files_untouched(env):
    src = make_download(env)
    env.qb.torrents = [torrent(src)]
    env.qb.fail_delete = True
    task_id = add_task(env, show_title="某番")

    body = env.client.post(f"/api/downloads/{task_id}/organize").json()

    assert body["status"] == "failed"
    assert "停止做种失败" in body["message"]
    assert src.exists()
    assert not env.media.exists()


def test_move_failure_keeps_files_and_can_be_retried_without_qbittorrent_task(env):
    src = make_download(env)
    env.qb.torrents = [torrent(src)]
    task_id = add_task(env, show_title="某番", season=1)
    blocker = env.media / "某番" / "Season 01" / "某番 - S01E05.mkv"
    blocker.parent.mkdir(parents=True)
    blocker.write_bytes(b"already here")

    first = env.client.post(f"/api/downloads/{task_id}/organize").json()

    assert first["status"] == "failed"
    assert "已有同名文件" in first["message"]
    assert src.read_bytes() == b"video"  # 原文件保留
    assert blocker.read_bytes() == b"already here"  # 没被覆盖
    saved = row(env, task_id)
    assert saved["file_path"] == str(src)  # 位置已记录，种子没了也能重试
    assert saved["organize_status"] == "failed"
    assert env.qb.torrents == []  # 种子已经停止做种并删除

    # 用户清掉冲突的文件后手动重试：qBittorrent 里已经没有这个任务，用记录的位置继续
    blocker.unlink()
    second = env.client.post(f"/api/downloads/{task_id}/organize").json()

    assert second["status"] == "done"
    assert blocker.read_bytes() == b"video"
    assert not src.exists()
    assert row(env, task_id)["organize_error"] is None


def test_qbittorrent_unreachable_changes_nothing(env):
    src = make_download(env)
    env.qb.torrents = [torrent(src)]
    env.qb.unreachable = True
    task_id = add_task(env)

    body = env.client.post(f"/api/downloads/{task_id}/organize").json()

    assert body["status"] == "failed"
    assert "连不上 qBittorrent" in body["message"]
    assert src.exists()
    assert row(env, task_id)["organize_status"] == "pending"  # 等连上后自动重试


def test_unknown_task_returns_404(env):
    assert env.client.post("/api/downloads/999/organize").status_code == 404


def test_show_title_falls_back_to_subscription_then_parsed_title(env):
    src = make_download(env, "[G] Parsed Name - 03 [1080p].mkv")
    env.qb.torrents = [torrent(src)]
    task_id = add_task(env, raw_title="[G] Parsed Name - 03 [1080p]", episode="03")
    body = env.client.post(f"/api/downloads/{task_id}/organize").json()
    assert body["status"] == "done"
    assert (env.media / "Parsed Name" / "Season 01" / "Parsed Name - S01E03.mkv").exists()

    # 有订阅时优先用订阅里的番名和季度
    src2 = make_download(env, "[G] Other - 04 [1080p].mkv")
    env.qb.torrents = [torrent(src2)]
    with sqlite3.connect(env.db) as conn:
        conn.execute("DELETE FROM download_tasks")
        conn.execute(
            "INSERT INTO subscriptions (id, bangumi_id, title, season) VALUES (7, 100, '订阅里的名字', 2)"
        )
    task2 = add_task(env, raw_title="[G] Other - 04 [1080p]", episode="04", subscription_id=7)
    assert env.client.post(f"/api/downloads/{task2}/organize").json()["status"] == "done"
    assert (env.media / "订阅里的名字" / "Season 02" / "订阅里的名字 - S02E04.mkv").exists()


def test_create_download_remembers_show_title_and_season(env):
    resp = env.client.post(
        "/api/downloads",
        json={
            "raw_title": "[G] 某番 - 01",
            "magnet_or_torrent": "magnet:?xt=urn:btih:" + "b" * 40,
            "episode": "01",
            "show_title": " 某番 ",
            "season": 2,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["show_title"] == "某番"
    assert body["season"] == 2
    assert body["organize_status"] == "pending"


async def test_auto_job_only_organizes_finished_pending_tasks(env):
    done_src = make_download(env, "[G] A - 01 [1080p].mkv")
    busy_src = make_download(env, "[G] B - 01 [1080p].mkv")
    env.qb.torrents = [
        TorrentStatus(**{**torrent(done_src).model_dump(), "gid": HASH}),
        TorrentStatus(**{**torrent(busy_src, progress=0.3, state="downloading").model_dump(), "gid": "b" * 40}),
    ]
    finished = add_task(env, raw_title="[G] A - 01 [1080p]", episode="01", show_title="A")
    unfinished = add_task(
        env,
        raw_title="[G] B - 01 [1080p]",
        episode="01",
        show_title="B",
        info_hash="b" * 40,
        external_gid="b" * 40,
    )

    await organize_service.auto_organize_job(env.app)

    assert row(env, finished)["organize_status"] == "done"
    assert row(env, unfinished)["organize_status"] == "pending"
    assert busy_src.exists()
    assert (env.media / "A" / "Season 01" / "A - S01E01.mkv").exists()


async def test_auto_job_skips_failed_tasks_and_respects_switch(env):
    src = make_download(env)
    env.qb.torrents = [torrent(src)]
    failed = add_task(env, show_title="某番", organize_status="failed", organize_error="之前失败了")

    await organize_service.auto_organize_job(env.app)
    assert row(env, failed)["organize_status"] == "failed"  # 失败的不自动重试，避免反复折腾
    assert src.exists()

    with sqlite3.connect(env.db) as conn:
        conn.execute("UPDATE download_tasks SET organize_status = 'pending'")
    off = env.client.put("/api/settings", json={"auto_organize": False})
    assert off.json()["auto_organize"] is False

    await organize_service.auto_organize_job(env.app)
    assert src.exists()  # 开关关闭时不动文件
    assert env.events == []

    env.client.put("/api/settings", json={"auto_organize": True})
    await organize_service.auto_organize_job(env.app)
    assert row(env, failed)["organize_status"] == "done"


async def test_auto_job_survives_qbittorrent_being_down(env):
    env.qb.unreachable = True
    task_id = add_task(env)

    await organize_service.auto_organize_job(env.app)  # 不应抛异常

    assert row(env, task_id)["organize_status"] == "pending"
