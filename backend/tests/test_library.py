"""「我的库」聚合接口测试（GET /api/anime/library）。"""

import json
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import Settings
from app.database import connect, init_db
from app.services.cache import write_cache


def _make_client(tmp_path, monkeypatch):
    def fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"library 接口不应发起外部网络请求: {request.url}")

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(fail_if_called)),
    )
    app = main_module.create_app(Settings(data_dir=tmp_path))
    return TestClient(app)


def test_library_empty(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch) as client:
        resp = client.get("/api/anime/library")

    assert resp.status_code == 200
    assert resp.json() == {"items": []}


@pytest.mark.asyncio
async def test_library_subscription_only(tmp_path, monkeypatch):
    db_path = tmp_path / "aniplay.db"
    await init_db(db_path)
    db = await connect(db_path)
    try:
        await db.execute(
            """
            INSERT INTO subscriptions (
                bangumi_id, title, poster_url, season, enabled,
                last_checked_at, last_check_status, last_check_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                501,
                "学生会也有洞！",
                "https://lain.bgm.tv/pic/cover/c/501.jpg",
                2,
                1,
                "2026-12-18 12:00:00",
                "ok",
                "已检查 3 条",
                "2026-12-17 08:00:00",
            ),
        )
        await db.commit()
    finally:
        await db.close()

    with _make_client(tmp_path, monkeypatch) as client:
        resp = client.get("/api/anime/library")

    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    item = items[0]
    assert item == {
        "bangumi_id": 501,
        "title": "学生会也有洞！",
        "cover": "https://lain.bgm.tv/pic/cover/c/501.jpg",
        "total_episodes": None,
        "subscribed": True,
        "subscription_id": 1,
        "enabled": True,
        "season": 2,
        "last_checked_at": "2026-12-18T12:00:00Z",
        "last_check_status": "ok",
        "last_check_message": "已检查 3 条",
        "downloaded_count": 0,
        "downloading_count": 0,
        "needs_attention": 0,
        "latest_activity_at": "2026-12-18T12:00:00Z",
    }


@pytest.mark.asyncio
async def test_library_manual_download_only(tmp_path, monkeypatch):
    db_path = tmp_path / "aniplay.db"
    await init_db(db_path)
    db = await connect(db_path)
    try:
        await db.execute(
            """
            INSERT INTO download_tasks (
                bangumi_id, raw_title, show_title, season, episode,
                magnet_or_torrent, info_hash, status, organize_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                601,
                "[SubGroup] Manual Anime - 01 [1080p].mkv",
                "手动下载番剧",
                1,
                "01",
                "magnet:?xt=urn:btih:aaa",
                "aaa",
                "downloading",
                "pending",
                "2026-12-18 10:00:00",
            ),
        )
        await db.commit()
    finally:
        await db.close()

    with _make_client(tmp_path, monkeypatch) as client:
        resp = client.get("/api/anime/library")

    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    item = items[0]
    assert item["bangumi_id"] == 601
    assert item["title"] == "手动下载番剧"
    assert item["subscribed"] is False
    assert item["subscription_id"] is None
    assert item["enabled"] is False
    assert item["season"] == 1
    assert item["downloaded_count"] == 0
    assert item["downloading_count"] == 1
    assert item["needs_attention"] == 0
    assert item["latest_activity_at"] == "2026-12-18T10:00:00Z"


@pytest.mark.asyncio
async def test_library_merged_dedup_and_counts(tmp_path, monkeypatch):
    db_path = tmp_path / "aniplay.db"
    await init_db(db_path)
    db = await connect(db_path)
    try:
        await db.execute(
            """
            INSERT INTO subscriptions (
                bangumi_id, title, poster_url, season, enabled,
                last_checked_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (701, "订阅标题优先", "https://example.com/701.jpg", 1, 1, "2026-12-18 09:00:00", "2026-12-17 09:00:00"),
        )
        tasks = [
            # 第 1 集有两个已整理/已完成任务，应去重只计 1 集
            (701, "ep1-a", "任务番名", " 01 ", "m1", "h1", "completed", "pending", "2026-12-18 10:00:00"),
            (701, "ep1-b", "任务番名", "01", "m2", "h2", "organized", "done", "2026-12-18 11:00:00"),
            # 第 2 集已完成但整理失败：计入 downloaded_count，也计入 needs_attention
            (701, "ep2", "任务番名", "02", "m3", "h3", "completed", "failed", "2026-12-18 12:00:00"),
            # 无 episode 的已完成任务，按任务数计（+1）
            (701, "ova", "任务番名", None, "m4", "h4", "completed", "pending", "2026-12-18 13:00:00"),
            # 下载中
            (701, "ep3", "任务番名", "03", "m5", "h5", "downloading", "pending", "2026-12-18 14:00:00"),
            # 下载失败
            (701, "ep4", "任务番名", "04", "m6", "h6", "failed", "pending", "2026-12-18 15:00:00"),
        ]
        for row in tasks:
            await db.execute(
                """
                INSERT INTO download_tasks (
                    bangumi_id, raw_title, show_title, episode,
                    magnet_or_torrent, info_hash, status, organize_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )
        await db.commit()
    finally:
        await db.close()

    with _make_client(tmp_path, monkeypatch) as client:
        resp = client.get("/api/anime/library")

    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    item = items[0]
    assert item["title"] == "订阅标题优先"
    assert item["downloaded_count"] == 3  # 01(去重), 02, None
    assert item["downloading_count"] == 1
    assert item["needs_attention"] == 2  # ep2(organize failed) + ep4(status failed)
    assert item["latest_activity_at"] == "2026-12-18T15:00:00Z"


@pytest.mark.asyncio
async def test_library_metadata_cache_v2_and_v1_fallback(tmp_path, monkeypatch):
    db_path = tmp_path / "aniplay.db"
    await init_db(db_path)
    db = await connect(db_path)
    try:
        # 801: 同时有 v2 和 v1 缓存，应优先用 v2
        await db.execute(
            "INSERT INTO subscriptions (bangumi_id, title, poster_url) VALUES (?, ?, ?)",
            (801, "番剧 801", "https://fallback.example/801.jpg"),
        )
        await write_cache(
            db,
            "bangumi:subject:801",
            json.dumps({"title": "旧版", "cover": "https://v1.example/801.jpg", "eps": 10}),
            ttl=timedelta(hours=6),
        )
        await write_cache(
            db,
            "bangumi:subject:v2:801",
            json.dumps({"title": "新版", "cover": "https://v2.example/801.jpg", "total_episodes": 3, "eps": 1}),
            ttl=timedelta(hours=6),
        )
        # 803: eps 为 0 时回退使用 total_episodes
        await db.execute(
            "INSERT INTO subscriptions (bangumi_id, title) VALUES (?, ?)",
            (803, "番剧 803"),
        )
        await write_cache(
            db,
            "bangumi:subject:v2:803",
            json.dumps({"title": "番剧 803", "total_episodes": 24, "eps": 0}),
            ttl=timedelta(hours=6),
        )

        # 802: 无订阅，只有手动下载（无 show_title），且只有 v1 缓存（使用 cover_large 和 eps）
        await db.execute(
            """
            INSERT INTO download_tasks (bangumi_id, raw_title, magnet_or_torrent, info_hash, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (802, "[Raw] 802 - 01", "magnet:?xt=urn:btih:802", "802", "completed"),
        )
        await write_cache(
            db,
            "bangumi:subject:802",
            json.dumps({"title": "缓存番名 802", "cover_large": "https://v1.example/802-large.jpg", "eps": 13}),
            ttl=timedelta(hours=6),
        )
        await db.commit()
    finally:
        await db.close()

    with _make_client(tmp_path, monkeypatch) as client:
        resp = client.get("/api/anime/library")

    assert resp.status_code == 200
    by_id = {item["bangumi_id"]: item for item in resp.json()["items"]}
    assert by_id[801]["cover"] == "https://v2.example/801.jpg"
    assert by_id[801]["total_episodes"] == 1
    assert by_id[802]["title"] == "缓存番名 802"
    assert by_id[802]["cover"] == "https://v1.example/802-large.jpg"
    assert by_id[802]["total_episodes"] == 13
    assert by_id[803]["total_episodes"] == 24


@pytest.mark.asyncio
async def test_library_ignores_null_bangumi_id_and_sorts_by_priority(tmp_path, monkeypatch):
    db_path = tmp_path / "aniplay.db"
    await init_db(db_path)
    db = await connect(db_path)
    try:
        # 应被忽略的 bangumi_id IS NULL 任务
        await db.execute(
            """
            INSERT INTO download_tasks (bangumi_id, raw_title, magnet_or_torrent, info_hash, status)
            VALUES (NULL, 'orphan task', 'magnet:?xt=urn:btih:null', 'nullhash', 'downloading')
            """
        )
        # 901: 普通已订阅，最新时间
        await db.execute(
            "INSERT INTO subscriptions (bangumi_id, title, last_checked_at) VALUES (?, ?, ?)",
            (901, "普通新活动", "2026-12-18 20:00:00"),
        )
        # 902: 普通已订阅，较早时间
        await db.execute(
            "INSERT INTO subscriptions (bangumi_id, title, last_checked_at) VALUES (?, ?, ?)",
            (902, "普通旧活动", "2026-12-18 08:00:00"),
        )
        # 903: 正在下载中
        await db.execute(
            """
            INSERT INTO download_tasks (bangumi_id, raw_title, show_title, magnet_or_torrent, info_hash, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (903, "dl", "下载中", "m903", "h903", "downloading", "2026-12-18 09:00:00"),
        )
        # 904: 有需要处理的失败任务（时间最早但应排第一）
        await db.execute(
            """
            INSERT INTO download_tasks (bangumi_id, raw_title, show_title, magnet_or_torrent, info_hash, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (904, "err", "异常", "m904", "h904", "failed", "2026-12-18 07:00:00"),
        )
        await db.commit()
    finally:
        await db.close()

    with _make_client(tmp_path, monkeypatch) as client:
        resp = client.get("/api/anime/library")

    assert resp.status_code == 200
    ordered_ids = [item["bangumi_id"] for item in resp.json()["items"]]
    assert ordered_ids == [904, 903, 901, 902]
