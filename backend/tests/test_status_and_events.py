"""活动记录、整体状态、错误格式、时间格式、单部番进度。"""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import download_service
from app.services.downloaders import DownloaderError


class DownQB:
    async def test_connection(self):
        raise DownloaderError("无法连接 qBittorrent")

    async def list_torrents(self, category="aniplay"):
        raise DownloaderError("无法连接 qBittorrent")

    async def add_torrent(self, *a, **k):
        pass


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(download_service, "build_qb", lambda _s: DownQB())
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield type("Env", (), {"app": app, "client": client, "db": settings.db_path})


def test_validation_errors_use_one_readable_envelope(env):
    resp = env.client.put("/api/settings", json={"media_dir": "relative/path"})
    assert resp.status_code == 422
    body = resp.json()
    assert isinstance(body["detail"], str) and "media_dir" in body["detail"]
    assert body["code"] == "validation_error" and isinstance(body["errors"], list)
    resp = env.client.get("/api/anime/search")  # 缺少必填参数
    assert resp.status_code == 422 and isinstance(resp.json()["detail"], str)


def test_unexpected_errors_become_json_with_cors_headers(env, monkeypatch):
    from app.routers import health

    async def boom(request):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(health, "get_schema_version", lambda db: boom(None))
    resp = env.client.get("/api/health", headers={"Origin": "http://127.0.0.1:5173"})
    assert resp.status_code == 500
    assert resp.json()["code"] == "internal_error"
    assert "secret" not in resp.text
    assert resp.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"


def test_timestamps_are_iso_utc_with_z(env):
    with sqlite3.connect(env.db) as conn:
        conn.execute(
            "INSERT INTO download_tasks (raw_title, magnet_or_torrent, status) VALUES ('x', 'magnet:?xt=urn:btih:" + "a" * 40 + "', 'completed')"
        )
    item = env.client.get("/api/downloads").json()["items"][0]
    assert item["created_at"].endswith("Z") and "T" in item["created_at"]


def test_status_reports_services_disks_and_counts(env):
    data = env.client.get("/api/status").json()
    assert data["qbittorrent"]["ok"] is False and "无法连接" in data["qbittorrent"]["detail"]
    assert data["jellyfin"]["configured"] is False
    assert data["download_disk"]["free_bytes"] and data["media_disk"]["total_bytes"]
    assert data["subscriptions"] == 0 and data["active_downloads"] == 0 and data["needs_attention"] == 0
    assert data["schema_version"] >= 6


def test_events_are_listed_newest_first_and_deduplicated(env):
    from app.services.events import record_event_for_path
    import asyncio

    async def go():
        for i in range(3):
            await record_event_for_path(env.db, "poll", f"消息{i}", level="info")
        # 同一件事连续发生只记一次（带 subscription_id 的才去重）
        for _ in range(3):
            await record_event_for_path(env.db, "poll", "连不上", level="error", subscription_id=None, task_id=None)

    asyncio.run(go())
    items = env.client.get("/api/events?limit=10").json()["items"]
    assert [e["message"] for e in items][:3] == ["连不上", "连不上", "连不上"]  # 无关联对象不去重
    assert items[0]["created_at"].endswith("Z")
    errors = env.client.get("/api/events?level=error").json()["items"]
    assert len(errors) == 3 and all(e["level"] == "error" for e in errors)
    assert env.client.get("/api/events?level=bogus").status_code == 422


def test_anime_progress_summarises_episodes(env):
    with sqlite3.connect(env.db) as conn:
        conn.execute("INSERT INTO subscriptions (bangumi_id, title) VALUES (42, '某番')")
        for ep, status, org in (("01", "organized", "done"), ("02", "completed", "failed"), ("03", "downloading", "pending")):
            conn.execute(
                "INSERT INTO download_tasks (bangumi_id, raw_title, episode, magnet_or_torrent, status, organize_status, info_hash) VALUES (42, 'x', ?, ?, ?, ?, ?)",
                (ep, "magnet:?xt=urn:btih:" + ep * 20, status, org, ep * 20),
            )
    data = env.client.get("/api/anime/42/progress").json()
    assert data["subscribed"] is True and data["downloaded"] == 2 and data["needs_attention"] == 1
    assert [e["episode"] for e in data["episodes"]] == ["01", "02", "03"]
    none = env.client.get("/api/anime/999/progress").json()
    assert none["subscribed"] is False and none["episodes"] == []


def test_event_dedupe_is_per_subscription_not_global(env):
    import asyncio

    from app.services.events import record_event_for_path

    async def go():
        for _ in range(3):  # 两个订阅交替失败，各自只记一次
            await record_event_for_path(env.db, "poll", "连不上", level="error", subscription_id=1)
            await record_event_for_path(env.db, "poll", "连不上", level="error", subscription_id=2)

    asyncio.run(go())
    assert len(env.client.get("/api/events").json()["items"]) == 2
