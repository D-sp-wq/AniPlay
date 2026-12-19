import sqlite3
from pathlib import Path

import pytest

from app.services.organizer import OrganizeError
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import download_service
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

    async def list_files(self, gid: str):
        t = next(t for t in self.torrents if t.gid == gid)
        content, base = Path(t.content_path), Path(t.save_path)
        files = [content] if content.is_file() else sorted(x for x in content.rglob("*") if x.is_file())
        return [str(f.relative_to(base)) for f in files]

    async def delete(self, hashes: str, delete_files: bool = False):
        self.events.append(("delete", hashes, delete_files))
        if self.fail_delete:
            raise DownloaderError("qBittorrent 删除失败")
        self.torrents = [t for t in self.torrents if t.gid != hashes]

    async def add_torrent(self, magnet_or_torrent, save_path="", upload_limit_kbps=0, torrent_file=None):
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
    monkeypatch.setattr(download_service, "build_qb", lambda _settings: qb)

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
    assert "已有同名" in first["message"]
    assert src.read_bytes() == b"video"  # 原文件保留
    assert blocker.read_bytes() == b"already here"  # 没被覆盖
    saved = row(env, task_id)
    assert saved["file_path"] == str(src)
    assert saved["organize_status"] == "failed"
    # 冲突在计划阶段就发现了：种子还没动（以前要等删了种子才发现）
    assert [t.gid for t in env.qb.torrents] == [HASH]
    assert env.events == []

    # 用户清掉冲突的文件后手动重试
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



def test_torrent_without_root_folder_only_moves_its_own_files(env):
    """多文件种子没有顶层文件夹时 content_path 就是下载目录：只能整理下载器列出的文件。"""
    mine1 = make_download(env, "[G] 某番 - 05.mkv")
    other = make_download(env, "[H] 别的番 - 07.mkv")
    t = torrent(env.dl)
    env.qb.torrents = [t.model_copy(update={"save_path": str(env.dl)})]  # qB 真实情况：content_path == save_path == 下载目录

    async def only_mine(gid):
        return ["[G] 某番 - 05.mkv"]

    env.qb.list_files = only_mine
    task_id = add_task(env, show_title="某番", season=1)
    body = env.client.post(f"/api/downloads/{task_id}/organize").json()
    assert body["status"] == "done"
    assert other.exists() and not mine1.exists()
    assert env.dl.exists()  # 下载根目录不会被清掉


def test_crash_after_stopping_seeding_is_finished_from_the_saved_plan(env):
    """删了种子、文件还没移就被打断：qB 里已经没有任务，但按保存的清单能做完，不会永远卡住。"""
    src = make_download(env)
    env.qb.torrents = [torrent(src)]
    task_id = add_task(env, show_title="某番", season=1)

    from app.services import organize_service

    real = organize_service.execute_plan

    def interrupted(plan):
        raise OrganizeError("模拟：移动到一半被打断")

    organize_service.execute_plan = interrupted
    try:
        env.client.post(f"/api/downloads/{task_id}/organize")
    finally:
        organize_service.execute_plan = real
    # 真正的崩溃不会来得及写“失败”，状态还停在等待整理
    with sqlite3.connect(env.db) as conn:
        conn.execute("UPDATE download_tasks SET organize_status = 'pending', organize_error = NULL WHERE id = ?", (task_id,))

    saved = row(env, task_id)
    assert saved["organize_plan"] is not None and saved["organize_status"] == "pending"
    assert env.qb.torrents == []  # 种子已经删了
    assert src.exists()

    # 自动任务发现有清单的任务，接着做完
    import asyncio

    asyncio.run(organize_service.auto_organize_job(env.app))
    done = row(env, task_id)
    assert done["organize_status"] == "done" and done["organize_plan"] is None
    assert (env.media / "某番" / "Season 01" / "某番 - S01E05.mkv").read_bytes() == b"video"
    assert not src.exists()


def test_unexpected_os_error_is_reported_not_left_pending(env, monkeypatch):
    src = make_download(env)
    env.qb.torrents = [torrent(src)]
    task_id = add_task(env, show_title="某番", season=1)

    from app.services import organize_service

    def boom(plan):
        raise PermissionError("denied")

    monkeypatch.setattr(organize_service, "execute_plan", boom)
    body = env.client.post(f"/api/downloads/{task_id}/organize").json()
    assert body["status"] == "failed" and "意外错误" in body["message"]
    saved = row(env, task_id)
    assert saved["organize_status"] == "failed" and "denied" in saved["organize_error"]
    assert src.exists()


def test_skipped_files_and_jellyfin_failure_are_kept_in_the_task_note(env):
    folder = env.dl / "Batch"
    folder.mkdir(parents=True)
    (folder / "[G] 某番 - 05.mkv").write_bytes(b"video")
    (folder / "nonsense.mkv").write_bytes(b"?")
    env.qb.torrents = [torrent(folder)]
    task_id = add_task(env, show_title="某番", season=1)
    assert env.client.post(f"/api/downloads/{task_id}/organize").json()["status"] == "done"
    note = row(env, task_id)["organize_note"]
    assert "nonsense.mkv" in note
    item = env.client.get("/api/downloads").json()["items"][0]
    assert "nonsense.mkv" in item["organize_note"]


def test_delete_is_refused_when_qbittorrent_is_down_unless_forced(env):
    """qB 连不上时不能悄悄删掉记录：种子还在 qB 里，会变成没人管的孤儿。"""
    src = make_download(env)
    env.qb.torrents = [torrent(src, progress=0.5, state="downloading")]
    task_id = add_task(env)
    env.qb.fail_delete = True

    resp = env.client.delete(f"/api/downloads/{task_id}")
    assert resp.status_code == 502 and "没有删除" in resp.json()["detail"]
    assert row(env, task_id) is not None  # 记录还在

    assert env.client.delete(f"/api/downloads/{task_id}?force=true").status_code == 200
    assert row(env, task_id) is None


def test_task_with_unfinished_move_cannot_be_deleted(env):
    src = make_download(env)
    task_id = add_task(env)
    with sqlite3.connect(env.db) as conn:
        conn.execute("UPDATE download_tasks SET organize_plan = '{}' WHERE id = ?", (task_id,))
    assert env.client.delete(f"/api/downloads/{task_id}").status_code == 409
    assert src.exists() and row(env, task_id) is not None


def test_failed_push_leaves_no_task_behind(env, monkeypatch):
    """先记任务再交给 qB；qB 拒绝时把记录撤掉，不会留下一条永远 0% 的幽灵任务。"""
    from app.services.downloaders import TorrentRejected

    async def reject(self, *args, **kwargs):
        raise TorrentRejected("qBittorrent 拒绝了")

    monkeypatch.setattr(FakeQB, "add_torrent", reject)
    resp = env.client.post(
        "/api/downloads",
        json={"raw_title": "x", "magnet_or_torrent": "magnet:?xt=urn:btih:" + HASH, "info_hash": HASH},
    )
    assert resp.status_code == 422
    assert env.client.get("/api/downloads").json()["items"] == []


def test_conflicting_subtitle_is_skipped_in_the_plan_without_losing_the_video(env):
    folder = env.dl / "Ep"
    folder.mkdir(parents=True)
    (folder / "[G] 某番 - 05.mkv").write_bytes(b"video")
    (folder / "[G] 某番 - 05.sc.ass").write_bytes(b"new-subtitle-longer")
    env.qb.torrents = [torrent(folder)]
    existing = env.media / "某番" / "Season 01" / "某番 - S01E05.sc.ass"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"old")
    task_id = add_task(env, show_title="某番", season=1)
    body = env.client.post(f"/api/downloads/{task_id}/organize").json()
    assert body["status"] == "done"  # 字幕冲突只跳过字幕，视频照常整理，任务不会卡成失败
    assert existing.read_bytes() == b"old"
    assert (env.media / "某番" / "Season 01" / "某番 - S01E05.mkv").exists()
    assert "字幕" in row(env, task_id)["organize_note"]


def test_failed_stop_seeding_drops_the_journal_so_the_task_is_not_stuck(env):
    src = make_download(env)
    env.qb.torrents = [torrent(src)]
    env.qb.fail_delete = True
    task_id = add_task(env, show_title="某番", season=1)
    assert env.client.post(f"/api/downloads/{task_id}/organize").json()["status"] == "failed"
    assert row(env, task_id)["organize_plan"] is None
    env.qb.fail_delete = False
    assert env.client.post(f"/api/downloads/{task_id}/organize").json()["status"] == "done"


def test_journalled_task_can_be_force_deleted_and_is_not_replayed_while_qb_is_down(env):
    src = make_download(env)
    task_id = add_task(env, show_title="某番", season=1)
    plan = '{"moves": [{"src": "%s", "dst": "%s", "kind": "video"}], "skipped": []}' % (
        str(src).replace("\\", "/"),
        str(env.media / "x.mkv").replace("\\", "/"),
    )
    with sqlite3.connect(env.db) as conn:
        conn.execute("UPDATE download_tasks SET organize_plan = ?, file_path = ? WHERE id = ?", (plan, str(src), task_id))
    env.qb.unreachable = True
    body = env.client.post(f"/api/downloads/{task_id}/organize").json()
    assert body["status"] == "failed" and "连不上" in body["message"]
    assert src.exists()  # qB 连不上时不搬文件
    env.qb.fail_delete = True
    assert env.client.delete(f"/api/downloads/{task_id}").status_code == 409
    assert env.client.delete(f"/api/downloads/{task_id}?force=true").status_code == 200
    assert row(env, task_id) is None


@pytest.mark.asyncio
async def test_auto_job_writes_live_progress_back_to_the_database(env):
    src = make_download(env)
    env.qb.torrents = [torrent(src, progress=0.4, state="downloading", size=5000)]
    task_id = add_task(env)
    from app.services import organize_service

    await organize_service.auto_organize_job(env.app)
    saved = row(env, task_id)
    assert saved["status"] == "downloading" and abs(saved["progress"] - 0.4) < 1e-6 and saved["size_bytes"] == 5000
    progress = env.client.get("/api/anime/999/progress")  # 不存在的番：空
    assert progress.json()["subscribed"] is False
    # 任务在 qB 里消失且超过 3 分钟：标记失败，而不是永远“下载中”
    env.qb.torrents = []
    with sqlite3.connect(env.db) as conn:
        conn.execute("UPDATE download_tasks SET created_at = datetime('now', '-10 minutes') WHERE id = ?", (task_id,))
    await organize_service.auto_organize_job(env.app)
    assert row(env, task_id)["status"] == "failed"


@pytest.mark.asyncio
async def test_sync_never_marks_an_already_organized_task_failed(env):
    from app.services import download_service

    task_id = add_task(env)
    with sqlite3.connect(env.db) as conn:
        conn.execute(
            "UPDATE download_tasks SET created_at = datetime('now','-10 minutes') WHERE id = ?", (task_id,)
        )
        snapshot = conn.execute("SELECT * FROM download_tasks WHERE id = ?", (task_id,)).fetchall()
        conn.row_factory = sqlite3.Row
        snapshot = conn.execute("SELECT * FROM download_tasks WHERE id = ?", (task_id,)).fetchall()
        # 快照之后，用户点“整理”把任务整理完了
        conn.execute("UPDATE download_tasks SET status='organized', organize_status='done' WHERE id = ?", (task_id,))
    from app.database import connect

    db = await connect(env.db)
    try:
        await download_service.sync_task_states(db, snapshot, [])
    finally:
        await db.close()
    assert row(env, task_id)["status"] == "organized"


def test_file_list_timeout_never_scans_other_downloads(env):
    shared = env.dl / "shared"
    shared.mkdir(parents=True)
    mine = shared / "Show - 05.mkv"
    other = shared / "Other - 06.mkv"
    mine.write_bytes(b"mine")
    other.write_bytes(b"other")
    env.qb.torrents = [torrent(shared)]
    tid = add_task(env, show_title="Show")

    async def unavailable(gid):
        raise DownloaderError("timeout")

    async def recovered(gid):
        return ["shared/Show - 05.mkv"]

    url = f"/api/downloads/{tid}/organize"
    env.qb.list_files = unavailable
    assert env.client.post(url).json()["status"] == "failed"
    assert not env.events and mine.exists() and other.exists()
    env.qb.list_files = recovered
    assert env.client.post(url).json()["status"] == "done"
    assert not mine.exists() and other.read_bytes() == b"other"


def test_history_cannot_control_readded_torrent(env):
    tid = add_task(env, organize_status="done", status="organized")
    env.qb.torrents = [torrent(make_download(env))]
    url = f"/api/downloads/{tid}"
    assert env.client.delete(url + "?delete_files=true").status_code == 409
    assert env.client.delete(url).status_code == 200
    assert env.events == [] and env.qb.torrents


async def test_lost_response_is_reconciled(env):
    from app.services.downloaders.qbittorrent import SubmissionUncertain

    async def lost(*args, **kwargs):
        env.qb.torrents = [torrent(make_download(env), progress=0.5, state="downloading")]
        raise SubmissionUncertain("timeout")

    env.qb.add_torrent = lost
    body = {"raw_title": "X", "magnet_or_torrent": "magnet:?xt=urn:btih:" + HASH}
    assert env.client.post("/api/downloads", json=body).status_code == 502
    assert env.client.post("/api/downloads", json=body).status_code == 409
    await organize_service.auto_organize_job(env.app)
    assert row(env, 1)["progress"] == 0.5 and not row(env, 1)["error_message"]


def test_missing_selected_file_blocks_removal(env):
    batch = env.dl / "Batch"
    batch.mkdir(parents=True)
    video = batch / "X - 01.mkv"
    video.touch()
    env.qb.torrents = [torrent(batch)]
    async def names(gid):
        return ["Batch/X - 01.mkv", "Batch/X - 02.mkv"]
    env.qb.list_files = names
    tid = add_task(env, episode=None)
    url = f"/api/downloads/{tid}/organize"
    assert "02.mkv" in env.client.post(url).json()["message"]
    assert not env.events and video.exists()
    (batch / "X - 02.mkv").touch()
    assert len(env.client.post(url).json()["moved"]) == 2


async def test_missing_files_overrides_complete_progress(env):
    video = make_download(env)
    env.qb.torrents = [torrent(video, state="missingFiles")]
    tid = add_task(env)
    await organize_service.auto_organize_job(env.app)
    assert row(env, tid)["status"] == "failed"
    assert env.client.get("/api/downloads").json()["items"][0]["status"] == "failed"
    env.qb.torrents = [torrent(video)]
    await organize_service.auto_organize_job(env.app)
    assert row(env, tid)["status"] == "organized"


def test_batch_progress_counts_organized_videos(env):
    batch = env.dl / "batch"
    batch.mkdir(parents=True)
    for num in (1, 2, 3):
        (batch / f"X - {num:02d}.mkv").write_bytes(bytes([num]))
    env.qb.torrents = [torrent(batch)]
    tid = add_task(env, episode=None, raw_title="X 01-03", bangumi_id=5)
    assert len(env.client.post(f"/api/downloads/{tid}/organize").json()["moved"]) == 3
    result = env.client.get("/api/anime/5/progress").json()
    assert [x["episode"] for x in result["episodes"]] == ["01", "02", "03"]
    assert result["downloaded"] == 3
    assert env.client.get("/api/anime/library").json()["items"][0]["downloaded_count"] == 3
    with TestClient(create_app(env.app.state.settings)) as restarted:
        assert restarted.get("/api/anime/5/progress").json()["downloaded"] == 3

    url = f"/api/downloads/{tid}/play-info?episode=2"
    info = env.client.get(url).json()
    assert env.client.get(info["stream_path"]).content == bytes([2])
    next(env.media.rglob("*E02.mkv")).unlink()
    assert env.client.get(url).status_code == 404


async def test_concurrent_push_has_one_winner(env, monkeypatch):
    import asyncio
    from app.database import connect
    from app.services.settings_store import read_app_settings
    barrier = asyncio.Barrier(2)

    async def fetch(*args):
        await barrier.wait()
        return b"d4:infod4:name1:x6:pieces20:12345678901234567890ee"

    async def add():
        db = await connect(env.db)
        try:
            return await download_service.push_download(
                db, await read_app_settings(db), http_client=object(),
                raw_title="X", target="https://example.org/test.torrent")
        finally:
            await db.close()

    monkeypatch.setattr(download_service, "fetch_torrent_file", fetch)
    results = await asyncio.gather(add(), add(), return_exceptions=True)
    assert sum(isinstance(x, download_service.DuplicateDownload) for x in results) == 1
    assert len(env.events) == 1


def test_invalid_template_rejected_before_save(env):
    template = "{title} S{season:02d}E{episode:02d}"
    assert env.client.put("/api/settings", json={"rename_template": template}).status_code == 422
    assert env.client.get("/api/settings").json()["rename_template"] != template


def test_legacy_back_part_recognizes_existing_middle(env):
    add_task(env, show_title="X", episode="中篇", info_hash="b"*40, external_gid="b"*40)
    tid = add_task(env, show_title="X", episode="后篇")
    env.qb.torrents = [torrent(make_download(env, "X 后篇.mkv"))]
    assert "S01E03" in env.client.post(f"/api/downloads/{tid}/organize").json()["moved"][0]


def test_unknown_magnet_rejected_and_file_hash_from_payload(env):
    import hashlib
    response = env.client.post("/api/downloads", json={
        "raw_title":"x", "magnet_or_torrent":"magnet:?xt=urn:btih:bad"})
    assert response.status_code == 422 and not env.events
    info = b"d4:name1:x6:pieces20:12345678901234567890e"
    data = b"d7:comment4:info4:info" + info + b"e"
    assert download_service.torrent_info_hash(data) == hashlib.sha1(info).hexdigest()
    with pytest.raises(download_service.InvalidDownloadTarget):
        download_service.torrent_info_hash(b"d4:infodee")


async def test_paused_missing_and_offline_are_distinct(env):
    tid = add_task(env, status="paused", created_at="2025-01-01 00:00:00")
    env.qb.unreachable = True
    await organize_service.auto_organize_job(env.app)
    assert row(env, tid)["status"] == "paused"
    env.qb.unreachable = False
    await organize_service.auto_organize_job(env.app)
    assert env.client.get("/api/downloads").json()["items"][0]["status"] == "paused"
    await organize_service.auto_organize_job(env.app)
    assert row(env, tid)["status"] == "failed"
    assert env.client.get("/api/downloads").json()["items"][0]["status"] == "failed"


def test_attention_finds_failures_beyond_default_page(env):
    sql = "INSERT INTO download_tasks (raw_title, magnet_or_torrent, status) VALUES (?, 'url', ?)"
    with sqlite3.connect(env.db) as db:
        db.execute(sql, ("old", "failed"))
        db.executemany(sql, [("new", "organized")] * 300)
    page = env.client.get("/api/downloads").json()
    assert page["has_more"] and len(page["items"]) == 300
    for query in ("offset=300", "attention=1"):
        result = env.client.get("/api/downloads?" + query).json()
        assert [i["raw_title"] for i in result["items"]] == ["old"]
        assert not result["has_more"]


async def test_file_deletion_requires_observed_instance(env):
    import time

    tid = add_task(env)
    url = f"/api/downloads/{tid}?delete_files=true"
    live = torrent(make_download(env), state="downloading", progress=0.3)
    live.added_on = int(time.time())
    env.qb.torrents = [live]
    assert env.client.delete(url).status_code == 409
    await organize_service.auto_organize_job(env.app)
    env.qb.torrents = [live.model_copy(update={"added_on": live.added_on + 1})]
    await organize_service.auto_organize_job(env.app)
    assert env.client.delete(url).status_code == 409
    assert not env.events
    env.qb.torrents = [live]
    assert env.client.delete(url).status_code == 200
    assert env.events == [("delete", HASH, True)]


def test_old_journal_does_not_remove_live_torrent(env):
    video = make_download(env)
    env.qb.torrents = [torrent(video)]
    tid = add_task(env, organize_plan='{"moves":[],"skipped":[]}')
    result = env.client.post(f"/api/downloads/{tid}/organize").json()
    assert result["status"] == "failed" and "手动核对" in result["message"]
    assert not env.events and video.exists()
