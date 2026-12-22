"""视频流与外部播放签名接口测试。"""

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import Settings
from app.database import connect, init_db
from app.services.settings_store import AppSettingsUpdate, update_app_settings


def _make_client(tmp_path, monkeypatch, *, passcode: str | None = None):
    def fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"stream 接口不应发起外部网络请求: {request.url}")

    monkeypatch.setattr(
        main_module,
        "create_http_client",
        lambda settings: httpx.AsyncClient(transport=httpx.MockTransport(fail_if_called)),
    )
    app = main_module.create_app(Settings(data_dir=tmp_path, passcode=passcode, auth_disabled=passcode is None))
    return TestClient(app)


async def _setup_dirs_and_task(tmp_path, *, organized_path=None, file_path=None, episode=None, raw_title="[G] Show - 01 [1080p].mp4"):
    db_path = tmp_path / "aniplay.db"
    await init_db(db_path)
    media_dir = tmp_path / "Anime"
    dl_dir = tmp_path / "Downloads"
    media_dir.mkdir(exist_ok=True)
    dl_dir.mkdir(exist_ok=True)
    db = await connect(db_path)
    try:
        await update_app_settings(db, AppSettingsUpdate(media_dir=str(media_dir), download_dir=str(dl_dir)))
        cur = await db.execute(
            """
            INSERT INTO download_tasks (
                bangumi_id, raw_title, episode, magnet_or_torrent, info_hash,
                status, organize_status, organized_path, file_path
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                100,
                raw_title,
                episode,
                "magnet:?xt=urn:btih:abc",
                f"hash-{episode or 'movie'}-{id(organized_path)}-{id(file_path)}",
                "organized" if organized_path else "completed",
                "done" if organized_path else "pending",
                str(organized_path) if organized_path else None,
                str(file_path) if file_path else None,
            ),
        )
        await db.commit()
        return cur.lastrowid
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_stream_matches_episode_in_organized_dir_and_supports_range(tmp_path, monkeypatch):
    season_dir = tmp_path / "Anime" / "Show" / "Season 01"
    season_dir.mkdir(parents=True)
    ep1 = season_dir / "Show - S01E01.mp4"
    ep2 = season_dir / "Show - S01E02.mp4"
    ep1.write_bytes(b"0123456789abcdef")
    ep2.write_bytes(b"AAAABBBBCCCCDDDD")

    task_id = await _setup_dirs_and_task(tmp_path, organized_path=season_dir, episode="02")

    with _make_client(tmp_path, monkeypatch) as client:
        info = client.get(f"/api/downloads/{task_id}/play-info")
        assert info.status_code == 200
        data = info.json()
        assert data["filename"] == "Show - S01E02.mp4"
        assert client.get(f"/api/downloads/{task_id}/play-info?episode=1").status_code == 404
        assert data["stream_path"] == f"/api/downloads/{task_id}/stream"

        resp = client.get(data["stream_path"], headers={"Range": "bytes=4-7"})
        assert resp.status_code == 206
        assert resp.content == b"BBBB"
        assert resp.headers["content-range"] == "bytes 4-7/16"


@pytest.mark.asyncio
async def test_stream_movie_single_file_and_download_fallback(tmp_path, monkeypatch):
    dl_dir = tmp_path / "Downloads"
    dl_dir.mkdir(parents=True, exist_ok=True)
    movie = dl_dir / "[Group] Movie [1080p].mkv"
    movie.write_bytes(b"movie-bytes")

    task_id = await _setup_dirs_and_task(
        tmp_path,
        file_path=movie,
        episode=None,
        raw_title="[Group] Movie [1080p].mkv",
    )

    with _make_client(tmp_path, monkeypatch) as client:
        info = client.get(f"/api/downloads/{task_id}/play-info")
        assert info.status_code == 200
        assert info.json()["filename"] == "[Group] Movie [1080p].mkv"
        stream = client.get(info.json()["stream_path"])
        assert stream.status_code == 200
        assert stream.content == b"movie-bytes"
        assert stream.headers["content-type"].startswith("video/x-matroska")


@pytest.mark.asyncio
async def test_stream_blocks_path_traversal(tmp_path, monkeypatch):
    outside = tmp_path / "secret.mp4"
    outside.write_bytes(b"secret")
    task_id = await _setup_dirs_and_task(tmp_path, organized_path=outside, episode="01")

    with _make_client(tmp_path, monkeypatch) as client:
        assert client.get(f"/api/downloads/{task_id}/play-info").status_code == 404
        assert client.get(f"/api/downloads/{task_id}/stream").status_code == 404


@pytest.mark.asyncio
async def test_stream_play_token_auth(tmp_path, monkeypatch):
    season_dir = tmp_path / "Anime" / "Show" / "Season 01"
    season_dir.mkdir(parents=True)
    ep1 = season_dir / "Show - S01E01.mp4"
    ep1.write_bytes(b"hello-video")

    task1 = await _setup_dirs_and_task(tmp_path, organized_path=season_dir, episode="01")

    with _make_client(tmp_path, monkeypatch, passcode="secret123") as client:
        login = client.post("/api/auth/login", json={"passcode": "secret123"})
        assert login.status_code == 200
        bearer = {"Authorization": f"Bearer {login.json()['token']}"}

        # 无 token 访问 stream 被拦截
        assert client.get(f"/api/downloads/{task1}/stream").status_code == 401

        info = client.get(f"/api/downloads/{task1}/play-info", headers=bearer)
        assert info.status_code == 200
        stream_path = info.json()["stream_path"]
        assert "play_token=" in stream_path

        # 合法 play_token 可直接拉流（无需 Bearer）
        ok = client.get(stream_path)
        assert ok.status_code == 200
        assert ok.content == b"hello-video"

        # 篡改 token 返回 401
        bad = client.get(f"/api/downloads/{task1}/stream?play_token=9999999999.deadbeef")
        assert bad.status_code == 401
        # 用 task1 的 token 访问 task2 返回 401
        token_val = stream_path.split("play_token=", 1)[1]
        assert client.get(f"/api/downloads/{task1 + 1}/stream?play_token={token_val}").status_code == 401


async def test_missing_second_episode_does_not_play_first(tmp_path, monkeypatch):
    directory = tmp_path / "Anime" / "Show" / "Season 01"
    directory.mkdir(parents=True)
    (directory / "X - S01E01.mkv").touch()
    task = await _setup_dirs_and_task(tmp_path, organized_path=directory, episode="02")
    with _make_client(tmp_path, monkeypatch) as client:
        assert client.get(f"/api/downloads/{task}/play-info").status_code == 404


@pytest.mark.asyncio
async def test_stream_is_never_gzipped_and_has_explicit_type(tmp_path, monkeypatch):
    """页面开了 gzip，但视频流必须原样返回，否则播放器没法拖动进度条。"""
    season_dir = tmp_path / "Anime" / "Show" / "Season 01"
    season_dir.mkdir(parents=True)
    content = bytes(range(256)) * 40
    (season_dir / "Show - S01E05.mkv").write_bytes(content)
    task_id = await _setup_dirs_and_task(tmp_path, organized_path=season_dir, episode="05")

    with _make_client(tmp_path, monkeypatch) as client:
        path = client.get(f"/api/downloads/{task_id}/play-info?episode=5").json()["stream_path"]
        resp = client.get(path, headers={"Accept-Encoding": "gzip"})
        assert resp.status_code == 200
        assert "content-encoding" not in resp.headers
        assert resp.headers["content-type"] == "video/x-matroska"
        assert resp.headers["accept-ranges"] == "bytes"
        assert resp.content == content
