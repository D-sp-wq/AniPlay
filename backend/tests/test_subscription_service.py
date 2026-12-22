"""订阅轮询测试：用假的资源站和假的 qBittorrent，不访问任何网络。"""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import download_service, subscription_service
from app.services.downloaders import DownloaderError, TorrentRejected
from app.services.parser import parse_title
from app.services.sources.base import ResourceItem, ResourceSearchResponse


def make_item(group: str, episode: int, hash_digit: str, res: str = "1080p", name: str = "某番") -> ResourceItem:
    title = f"[{group}] {name} - {episode:02d} [{res}][简日内嵌]"
    return ResourceItem(
        source="mikan",
        title=title,
        magnet=f"magnet:?xt=urn:btih:{hash_digit * 40}",
        info_hash=hash_digit * 40,
        parsed=parse_title(title),
    )


class FakeSources:
    """假的资源站：按搜索关键词返回事先准备好的结果。"""

    def __init__(self):
        self.results: dict[str, list[ResourceItem]] = {}
        self.warnings: list[str] = []
        self.fail_for: set[str] = set()
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, client, keyword, source="all", limit=40):
        self.calls.append((keyword, source))
        if keyword in self.fail_for:
            raise RuntimeError("boom")
        return ResourceSearchResponse(items=list(self.results.get(keyword, [])), warnings=list(self.warnings))


class FakeQB:
    def __init__(self):
        self.added: list[str] = []
        self.down = False
        self.reject: set[str] = set()  # 这些链接会被 qBittorrent 拒绝
        self.on_add = None  # 推送时执行的回调（模拟“推送期间发生了别的事”）

    async def delete(self, hashes, delete_files=False):
        pass

    async def add_torrent(self, magnet_or_torrent, save_path="", upload_limit_kbps=0, torrent_file=None):
        if self.down:
            raise DownloaderError("无法连接 qBittorrent")
        if magnet_or_torrent in self.reject:
            raise TorrentRejected("qBittorrent 拒绝了该种子或磁力链接")
        if self.on_add:
            self.on_add()
        self.added.append(magnet_or_torrent)


@pytest.fixture
def env(tmp_path, monkeypatch):
    sources, qb = FakeSources(), FakeQB()
    monkeypatch.setattr(subscription_service, "search_resources", sources)
    monkeypatch.setattr(download_service, "build_qb", lambda _s: qb)
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    app = create_app(settings)
    with TestClient(app) as client:
        yield type("Env", (), {"app": app, "client": client, "sources": sources, "qb": qb, "db": settings.db_path})


def subscribe(env, bangumi_id=1, title="某番", **extra) -> int:
    body = {"bangumi_id": bangumi_id, "title": title, **extra}
    resp = env.client.post("/api/subscriptions", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def check(env, sub_id) -> dict:
    resp = env.client.post(f"/api/subscriptions/{sub_id}/check")
    assert resp.status_code == 200, resp.text
    return resp.json()


def sub_row(env, sub_id) -> dict:
    return next(s for s in env.client.get("/api/subscriptions").json() if s["id"] == sub_id)


def tasks(env) -> list[sqlite3.Row]:
    with sqlite3.connect(env.db) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute("SELECT * FROM download_tasks ORDER BY id").fetchall()


def test_first_check_downloads_only_latest_episode(env):
    env.sources.results["某番"] = [make_item("ANi", 3, "3"), make_item("ANi", 2, "2"), make_item("ANi", 1, "1")]
    sub_id = subscribe(env, season=1)
    result = check(env, sub_id)

    assert result["status"] == "ok"
    assert result["downloaded"] == ["第 03 集"]
    assert result["found"] == 3 and result["matched"] == 3
    assert env.qb.added == ["magnet:?xt=urn:btih:" + "3" * 40]
    [task] = tasks(env)
    assert task["subscription_id"] == sub_id and task["show_title"] == "某番" and task["season"] == 1
    assert task["episode"] == "03"
    row = sub_row(env, sub_id)
    assert row["last_check_status"] == "ok" and row["last_checked_at"] and "第 03 集" in row["last_check_message"]


def test_new_episode_downloads_once_and_repeat_checks_do_nothing(env):
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    sub_id = subscribe(env)
    check(env, sub_id)

    env.sources.results["某番"] = [make_item("ANi", 2, "2"), make_item("ANi", 1, "1")]
    assert check(env, sub_id)["downloaded"] == ["第 02 集"]
    assert check(env, sub_id)["downloaded"] == []
    assert check(env, sub_id)["downloaded"] == []
    assert len(env.qb.added) == 2 and len(tasks(env)) == 2


def test_same_episode_from_other_group_or_site_is_not_downloaded_again(env):
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    sub_id = subscribe(env)
    check(env, sub_id)

    env.sources.results["某番"] = [make_item("LoliHouse", 1, "9"), make_item("ANi", 1, "1", res="720p")] + env.sources.results["某番"]
    assert check(env, sub_id)["downloaded"] == []
    assert len(env.qb.added) == 1


def test_deleting_a_download_task_does_not_cause_redownload(env):
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    sub_id = subscribe(env)
    check(env, sub_id)
    task_id = tasks(env)[0]["id"]
    assert env.client.delete(f"/api/downloads/{task_id}").status_code == 200

    assert check(env, sub_id)["downloaded"] == []
    assert tasks(env) == []


def test_resource_already_downloaded_manually_is_skipped(env):
    env.sources.results["某番"] = [make_item("ANi", 5, "5")]
    resp = env.client.post(
        "/api/downloads",
        json={"raw_title": "x", "magnet_or_torrent": "magnet:?xt=urn:btih:" + "5" * 40, "info_hash": "5" * 40},
    )
    assert resp.status_code == 201
    sub_id = subscribe(env)
    assert check(env, sub_id)["downloaded"] == []
    assert len(env.qb.added) == 1  # 只有手动那一次


def test_rules_are_applied_and_search_keyword_is_used(env):
    env.sources.results["Frieren"] = [
        make_item("ANi", 4, "a", res="720p", name="Frieren"),
        make_item("LoliHouse", 4, "b", res="1080p", name="Frieren"),
        make_item("LoliHouse", 3, "c", res="1080p", name="Frieren"),
    ]
    sub_id = subscribe(
        env, title="葬送的芙莉莲", search_keyword="Frieren",
        subgroup_filter="LoliHouse", resolution_filter="1080p", exclude_keywords="繁日",
    )
    result = check(env, sub_id)
    assert env.sources.calls == [("Frieren", "all")]
    assert result["matched"] == 2 and result["downloaded"] == ["第 04 集"]
    assert env.qb.added == ["magnet:?xt=urn:btih:" + "b" * 40]
    assert tasks(env)[0]["show_title"] == "葬送的芙莉莲"


def test_new_subscription_without_keyword_searches_by_title(env):
    sub_id = subscribe(env, title="某番")
    check(env, sub_id)
    assert env.sources.calls == [("某番", "all")]


def test_unreachable_sources_report_error_and_keep_first_run_state(env):
    env.sources.warnings = ["Mikan 连接超时，请检查代理设置"]
    sub_id = subscribe(env)
    result = check(env, sub_id)
    assert result["status"] == "error" and "Mikan" in result["message"]
    row = sub_row(env, sub_id)
    assert row["last_check_status"] == "error" and row["last_checked_at"]

    # 站点恢复后正常工作，仍按“第一次”处理
    env.sources.warnings = []
    env.sources.results["某番"] = [make_item("ANi", 2, "2"), make_item("ANi", 1, "1")]
    assert check(env, sub_id)["downloaded"] == ["第 02 集"]


def test_partial_site_failure_still_downloads_from_working_site(env):
    env.sources.warnings = ["DMHY 请求失败：ConnectError"]
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    sub_id = subscribe(env)
    result = check(env, sub_id)
    assert result["status"] == "ok" and result["downloaded"] == ["第 01 集"]
    assert "DMHY" in sub_row(env, sub_id)["last_check_message"]


def test_downloader_down_records_error_and_retries_next_time(env):
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    sub_id = subscribe(env)
    env.qb.down = True
    result = check(env, sub_id)
    assert result["status"] == "error" and "qBittorrent" in result["message"]
    assert tasks(env) == []

    env.qb.down = False
    assert check(env, sub_id)["downloaded"] == ["第 01 集"]
    assert len(tasks(env)) == 1


def test_search_exception_in_one_subscription_does_not_stop_others(env):
    env.sources.results["好番"] = [make_item("ANi", 1, "1", name="好番")]
    env.sources.fail_for.add("坏番")
    bad = subscribe(env, bangumi_id=1, title="坏番")
    good = subscribe(env, bangumi_id=2, title="好番")

    resp = env.client.post("/api/subscriptions/check-all")
    assert resp.status_code == 200
    assert resp.json() == {"checked": 2, "downloaded": 1, "errors": 1}
    assert sub_row(env, bad)["last_check_status"] == "error"
    assert sub_row(env, good)["last_check_status"] == "ok"


def test_paused_subscriptions_are_skipped_by_check_all(env):
    sub_id = subscribe(env, enabled=False)
    resp = env.client.post("/api/subscriptions/check-all")
    assert resp.json() == {"checked": 0, "downloaded": 0, "errors": 0}
    assert env.sources.calls == []
    assert sub_row(env, sub_id)["last_checked_at"] is None


def test_editing_rules_resets_first_run_so_old_episodes_are_not_backfilled(env):
    items = [make_item("ANi", n, str(n)) for n in (3, 2, 1)]
    items += [make_item("LoliHouse", n, "abc"[n - 1]) for n in (3, 2, 1)]
    env.sources.results["某番"] = items
    sub_id = subscribe(env, subgroup_filter="ANi")
    check(env, sub_id)  # 下载第 3 集，第 2、1 集只记录

    resp = env.client.patch(f"/api/subscriptions/{sub_id}", json={"subgroup_filter": "LoliHouse"})
    assert resp.status_code == 200 and resp.json()["subgroup_filter"] == "LoliHouse"
    assert check(env, sub_id)["downloaded"] == []  # 这些集数都已经处理过了
    assert len(env.qb.added) == 1


def test_check_unknown_subscription_is_404(env):
    assert env.client.post("/api/subscriptions/999/check").status_code == 404


def test_check_requires_known_source_values(env):
    resp = env.client.post("/api/subscriptions", json={"bangumi_id": 3, "title": "x", "source": "nyaa"})
    assert resp.status_code == 422


def test_poll_job_never_raises(env, monkeypatch):
    async def boom(app, pause_seconds=2.0):
        raise RuntimeError("boom")

    monkeypatch.setattr(subscription_service, "poll_all_subscriptions", boom)
    import asyncio
    asyncio.run(subscription_service.poll_job(env.app))


def test_scheduler_registers_poll_job_when_enabled(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path / "data", scheduler_enabled=True, poll_interval_minutes=45)
    app = create_app(settings)
    with TestClient(app):
        job = app.state.scheduler.get_job("poll-subscriptions")
        assert job is not None
        assert job.trigger.interval.total_seconds() == 45 * 60
        assert app.state.scheduler.get_job("auto-organize") is not None


def magnet(digit: str) -> str:
    return "magnet:?xt=urn:btih:" + digit * 40


def test_one_rejected_torrent_does_not_block_the_rest(env):
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    sub_id = subscribe(env)
    check(env, sub_id)

    # 第 2 集的链接被 qBittorrent 拒绝，第 3 集正常
    env.sources.results["某番"] = [make_item("ANi", 3, "3"), make_item("ANi", 2, "2")] + env.sources.results["某番"]
    env.qb.reject.add(magnet("2"))
    result = check(env, sub_id)
    assert result["downloaded"] == ["第 03 集"]
    assert "第 02 集" in result["message"] and "拒绝" in result["message"]
    assert result["status"] == "ok"

    # 被拒绝的那个不会无限重试；同一集的另一个版本仍可以被尝试
    assert check(env, sub_id)["downloaded"] == []
    env.sources.results["某番"].insert(0, make_item("LoliHouse", 2, "9"))
    assert check(env, sub_id)["downloaded"] == ["第 02 集"]
    assert env.qb.added[-1] == magnet("9")


def test_downloaded_items_are_remembered_immediately(env):
    """推送成功后马上记录：即使后面一集失败，前面成功的也已经记下，删掉任务不会重复下载。"""
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    sub_id = subscribe(env)
    check(env, sub_id)

    env.sources.results["某番"] = [make_item("ANi", 3, "3"), make_item("ANi", 2, "2"), make_item("ANi", 1, "1")]
    env.qb.reject.add(magnet("3"))  # 第 2 集成功，第 3 集被拒绝
    check(env, sub_id)
    assert env.qb.added[-1] == magnet("2")
    seen = sqlite3.connect(env.db).execute(
        "SELECT resource_key, kind FROM subscription_seen WHERE subscription_id = ? ORDER BY id", (sub_id,)
    ).fetchall()
    assert ("2" * 40, "downloaded") in seen
    assert ("3" * 40, "failed") in seen


def test_subscription_deleted_during_push_is_handled_gracefully(env):
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    sub_id = subscribe(env)
    env.qb.on_add = lambda: _delete_sub(env, sub_id)

    resp = env.client.post(f"/api/subscriptions/{sub_id}/check")
    assert resp.status_code == 404  # 不是 500
    # 服务仍然正常
    assert env.client.get("/api/subscriptions").status_code == 200


def _delete_sub(env, sub_id):
    conn = sqlite3.connect(env.db)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("DELETE FROM subscriptions WHERE id = ?", (sub_id,))
    conn.commit()
    conn.close()


def test_saving_unchanged_rules_does_not_reset_first_run(env):
    env.sources.results["某番"] = [make_item("ANi", 3, "3"), make_item("ANi", 2, "2")]
    sub_id = subscribe(env, subgroup_filter="ANi")
    check(env, sub_id)
    with sqlite3.connect(env.db) as conn:
        assert conn.execute("SELECT baseline_done FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()[0] == 1

    same = {"subgroup_filter": "ANi", "season": 1, "search_keyword": "", "source": "all"}
    assert env.client.patch(f"/api/subscriptions/{sub_id}", json=same).status_code == 200
    with sqlite3.connect(env.db) as conn:
        assert conn.execute("SELECT baseline_done FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()[0] == 1

    env.client.patch(f"/api/subscriptions/{sub_id}", json={"resolution_filter": "1080p"})
    with sqlite3.connect(env.db) as conn:
        assert conn.execute("SELECT baseline_done FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()[0] == 0
    # 只改开关不算改规则
    check(env, sub_id)
    env.client.patch(f"/api/subscriptions/{sub_id}", json={"enabled": False})
    with sqlite3.connect(env.db) as conn:
        assert conn.execute("SELECT baseline_done FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()[0] == 1


def test_continuous_numbering_with_offset_downloads_each_episode_once(env):
    """续作常见情况：有的字幕组用连续编号（38），有的用本季编号（10），同一集只下一次，任务里记本季集数。"""
    env.sources.results["某番"] = [
        make_item("绿茶", 38, "a", name="某番 第二季"),
        make_item("jibaketa", 10, "b", name="某番 第二季"),
        make_item("绿茶", 37, "c", name="某番 第二季"),
    ]
    sub_id = subscribe(env, season=2, episode_offset=28, max_episode=10)
    result = check(env, sub_id)
    assert result["downloaded"] == ["第 10 集"]
    assert [t["episode"] for t in tasks(env)] == ["10"]
    row = sub_row(env, sub_id)
    assert row["episode_offset"] == 28 and row["max_episode"] == 10

    env.sources.results["某番"].insert(0, make_item("绿茶", 39, "d", name="某番 第二季"))  # 超出 10 集，视为异常编号
    assert check(env, sub_id)["downloaded"] == []


def test_without_offset_continuous_numbers_are_ignored_when_max_episode_is_known(env):
    env.sources.results["某番"] = [make_item("绿茶", 38, "a", name="某番 第二季")]
    sub_id = subscribe(env, season=2, max_episode=10)
    result = check(env, sub_id)
    assert result["downloaded"] == [] and result["matched"] == 0
    assert tasks(env) == []


def test_edit_validation_rejects_negative_offset(env):
    sub_id = subscribe(env)
    assert env.client.patch(f"/api/subscriptions/{sub_id}", json={"episode_offset": -1}).status_code == 422


def test_nothing_matching_does_not_count_as_first_check(env):
    """规则或关键词写错、一条都没匹配上时，不算完成第一次检查：之后匹配上了也只下最新一集，不会补下旧集。"""
    env.sources.results["某番"] = [make_item("别的组", 1, "f")]
    sub_id = subscribe(env, subgroup_filter="ANi")
    assert check(env, sub_id)["matched"] == 0

    env.sources.results["某番"] = [make_item("ANi", n, str(n)) for n in (5, 4, 3, 2, 1)]
    assert check(env, sub_id)["downloaded"] == ["第 05 集"]


def test_finished_season_is_paused_automatically(env):
    env.sources.results["某番"] = [make_item("ANi", 12, "c")]
    sub_id = subscribe(env, max_episode=12)
    result = check(env, sub_id)
    assert result["downloaded"] == ["第 12 集"]
    assert "追完" not in result["message"]
    assert sub_row(env, sub_id)["enabled"] is True
    with sqlite3.connect(env.db) as db:
        db.execute("UPDATE download_tasks SET status='completed'")
    assert "追完" in check(env, sub_id)["message"]
    assert sub_row(env, sub_id)["enabled"] is False


def test_stored_episode_is_not_offset_twice_when_loading_seen_episodes(env):
    """offset=2：本地第 5 集存成“05”，重新载入时不能被再减一次变成第 3 集，导致第 3 集被误当成已下载。"""
    env.sources.results["某番"] = [make_item("ANi", 3, "3")]
    sub_id = subscribe(env, episode_offset=2)
    check(env, sub_id)  # 起点第 1 集，之后第 3 集迟到仍应补上
    env.sources.results["某番"] = [make_item("ANi", 7, "7")]
    check(env, sub_id)
    assert tasks(env)[1]["episode"] == "05"
    env.sources.results["某番"] = [make_item("ANi", 5, "5"), make_item("ANi", 7, "7")]  # 5 → 本季第 3 集
    assert check(env, sub_id)["downloaded"] == ["第 03 集"]


def test_a_page_that_is_not_rss_is_an_error_not_a_quiet_ok():
    from app.services.sources.base import SourceError
    from app.services.sources.mikan import MikanSource

    with pytest.raises(SourceError, match="不是有效的 RSS"):
        MikanSource.parse_rss("<html><body>Just a moment...</body></html>")
    empty_but_valid = '<?xml version="1.0"?><rss version="2.0"><channel><title>x</title></channel></rss>'
    assert MikanSource.parse_rss(empty_but_valid) == []


def test_new_season_is_independent(env):
    sub = subscribe(env)
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    check(env, sub)
    env.client.patch(f"/api/subscriptions/{sub}", json={"season": 2})
    env.sources.results["某番"] = [make_item("ANi", 1, "2", name="某番 S02")]
    assert check(env, sub)["downloaded"] == ["第 01 集"]
    assert check(env, sub)["downloaded"] == []
    assert [x["season"] for x in tasks(env)] == [1, 2]


def test_gap_prevents_completion(env):
    sid = subscribe(env, max_episode=3)
    for n in (1, 3):
        env.sources.results["某番"] = [make_item("ANi", n, str(n))]
        check(env, sid)
    with sqlite3.connect(env.db) as db:
        db.execute("UPDATE download_tasks SET status='organized'")
    assert "追完" not in check(env, sid)["message"]
    assert sub_row(env, sid)["enabled"]


def test_pause_during_search(env, monkeypatch):
    sid = subscribe(env)
    async def search(*args, **kwargs):
        with sqlite3.connect(env.db) as db:
            db.execute("UPDATE subscriptions SET enabled=0 WHERE id=?", (sid,))
        return ResourceSearchResponse(items=[make_item("ANi", 1, "a")])
    monkeypatch.setattr(subscription_service, "search_resources", search)
    assert env.client.post("/api/subscriptions/check-all").json()["downloaded"] == 0
    assert not env.qb.added and not tasks(env)


def test_manual_uses_subscription_offset(env):
    sid = subscribe(env, season=2, episode_offset=12)
    for ep, digit in [("13","a"), ("01","b")]:
        res = env.client.post("/api/downloads", json={
            "subscription_id":sid, "episode":ep, "raw_title": "X S02 - " + ep,
            "magnet_or_torrent":magnet(digit)})
        assert res.status_code == 201
        assert res.json()["episode"] == "01" and res.json()["season"] == 2


def test_skip_previous_finale_when_continuous(env):
    sid = subscribe(env, season=2, episode_offset=12, max_episode=12)
    env.sources.results["某番"] = [make_item("ANi", 12, "a"), make_item("ANi", 13, "b")]
    assert check(env, sid)["downloaded"] == ["第 01 集"]
    assert env.qb.added == [magnet("b")] and sub_row(env, sid)["enabled"]


def test_late_old_results_do_not_backfill(env):
    sid = subscribe(env)
    env.sources.results["某番"] = [make_item("ANi", 8, "8")]
    check(env, sid)
    env.sources.results["某番"] = [make_item("ANi", n, str(n)) for n in range(1, 10)]
    assert check(env, sid)["downloaded"] == ["第 09 集"]


def test_pause_between_pushes_then_resume(env):
    sid = subscribe(env)
    env.sources.results["某番"] = [make_item("ANi", 1, "1")]
    check(env, sid)
    env.sources.results["某番"] = [make_item("ANi", n, str(n)) for n in (2, 3)]

    def pause():
        with sqlite3.connect(env.db) as db:
            db.execute("UPDATE subscriptions SET enabled=0,revision=revision+1 WHERE id=?", (sid,))

    env.qb.on_add = pause
    check(env, sid)
    assert env.qb.added == [magnet("1"), magnet("2")]
    check(env, sid)
    assert len(env.qb.added) == 2
    env.qb.on_add = None
    assert env.client.patch(f"/api/subscriptions/{sid}", json={"enabled":True}).status_code == 200
    check(env, sid)
    assert env.qb.added == [magnet("1"), magnet("2"), magnet("3")]


def test_auto_tracking_converts_numbers_and_skips_other_works(env, monkeypatch):
    """《药屋》第三季的 49 是本季第 1 集；同系列别的作品不能被自动下载。"""
    from app.services.subject_matching import MatchInfo

    async def info(*_args):
        return MatchInfo(title="某番 第三季", base_title="某番", season=3, offset=48, total=12, other_works=["外传篇"])

    monkeypatch.setattr(subscription_service, "get_match_info", info)
    env.sources.results["某番 第三季"] = [
        make_item("乙", 52, "3", name="某番 外传篇 第三季"),
        make_item("甲", 50, "2", name="某番 第三季"),
        make_item("甲", 49, "1", name="某番 第三季"),
    ]
    sub_id = subscribe(env, title="某番 第三季", season=3, max_episode=12)
    assert check(env, sub_id)["downloaded"] == ["第 02 集"]
    [task] = tasks(env)
    assert task["episode"] == "02" and task["season"] == 3


@pytest.mark.parametrize("offset, downloaded", [(1, ["第 11 集"]), (0, [])])
def test_auto_tracking_also_finds_releases_without_the_suffix(env, monkeypatch, offset, downloaded):
    """很多字幕组不写“第二&第三赛段”；分不清是哪一部分时宁可不下载。"""
    from app.services.subject_matching import MatchInfo

    title = "某番 第二&第三赛段"

    async def info(*_args):
        return MatchInfo(title=title, base_title="某番", offset=offset, total=11)

    monkeypatch.setattr(subscription_service, "get_match_info", info)
    env.sources.results["某番"] = [make_item("甲", 12, "2"), make_item("甲", 11, "1")]
    assert check(env, subscribe(env, title=title, max_episode=11))["downloaded"] == downloaded
