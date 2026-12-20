"""播放地址：把媒体库里整理好的一集交给 IINA 等播放器。"""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers.media import find_episode_file


def _setup(tmp_path, *, files=("番 - S01E05.mkv", "番 - S01E06.mp4"), episode="05", organized=True):
    media = tmp_path / "media"
    season = media / "番" / "Season 01"
    season.mkdir(parents=True)
    for name in files:
        (season / name).write_bytes(bytes(range(256)) * 40)  # 10240 字节
    (tmp_path / "dl").mkdir()
    app = create_app(Settings(data_dir=tmp_path / "data"))
    client = TestClient(app)
    client.__enter__()
    assert client.put("/api/settings", json={"media_dir": str(media), "download_dir": str(tmp_path / "dl")}).status_code == 200
    db = sqlite3.connect(app.state.settings.db_path)
    cur = db.execute(
        """INSERT INTO download_tasks (bangumi_id, raw_title, magnet_or_torrent, episode, status,
                                       organize_status, organized_path)
           VALUES (1, 'x', 'magnet:?', ?, ?, ?, ?)""",
        (episode, "organized" if organized else "completed", "done" if organized else "pending", str(season)),
    )
    db.commit()
    task_id = cur.lastrowid
    db.close()
    return client, task_id, season


def test_play_link_streams_the_right_episode_with_seeking(tmp_path):
    client, task_id, season = _setup(tmp_path)
    try:
        resp = client.post(f"/api/media/{task_id}/play-link")
        assert resp.status_code == 200
        link = resp.json()
        assert link["filename"] == "番 - S01E05.mkv"
        assert link["url"].startswith("/media-stream/")

        full = client.get(link["url"], headers={"Accept-Encoding": "gzip"})
        assert full.status_code == 200
        assert full.headers["content-type"] == "video/x-matroska"
        assert "content-encoding" not in full.headers  # 视频不压缩
        assert full.headers.get("accept-ranges") == "bytes"
        assert len(full.content) == 10240

        # 拖动进度条：只要中间一段
        part = client.get(link["url"], headers={"Range": "bytes=1000-1999"})
        assert part.status_code == 206
        assert part.content == (season / "番 - S01E05.mkv").read_bytes()[1000:2000]
    finally:
        client.__exit__(None, None, None)


def test_stream_rejects_tampered_or_expired_links(tmp_path):
    client, task_id, _ = _setup(tmp_path)
    try:
        url = client.post(f"/api/media/{task_id}/play-link").json()["url"]
        _, _, tid, expires, sig, name = url.split("/")
        assert client.get(f"/media-stream/{tid}/{expires}/{'0' * 32}/{name}").status_code == 403
        assert client.get(f"/media-stream/{tid}/{int(expires) + 1}/{sig}/{name}").status_code == 403
        assert client.get(f"/media-stream/{tid}/1000/{sig}/{name}").status_code == 403
    finally:
        client.__exit__(None, None, None)


def test_play_link_requires_organized_episode(tmp_path):
    client, task_id, _ = _setup(tmp_path, organized=False)
    try:
        resp = client.post(f"/api/media/{task_id}/play-link")
        assert resp.status_code == 409
        assert "整理" in resp.json()["detail"]
        assert client.post("/api/media/99999/play-link").status_code == 404
    finally:
        client.__exit__(None, None, None)


def test_play_link_refuses_files_outside_media_library(tmp_path):
    client, task_id, _ = _setup(tmp_path)
    try:
        outside = tmp_path / "elsewhere"
        outside.mkdir()
        (outside / "x - S01E05.mkv").write_bytes(b"secret")
        db = sqlite3.connect(client.app.state.settings.db_path)
        db.execute("UPDATE download_tasks SET organized_path = ? WHERE id = ?", (str(outside), task_id))
        db.commit()
        db.close()
        assert client.post(f"/api/media/{task_id}/play-link").status_code == 403
    finally:
        client.__exit__(None, None, None)


def test_passcode_protects_link_but_not_the_signed_stream(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIPLAY_AUTH_DISABLED", "false")
    monkeypatch.setenv("ANIPLAY_PASSCODE", "test-passcode-123")
    from app.config import get_settings

    get_settings.cache_clear()
    media = tmp_path / "media" / "番" / "Season 01"
    media.mkdir(parents=True)
    (media / "番 - S01E01.mp4").write_bytes(b"0" * 2000)
    app = create_app(Settings(data_dir=tmp_path / "data", auth_disabled=False, passcode="test-passcode-123"))
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={"passcode": "test-passcode-123"}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert client.put(
            "/api/settings", json={"media_dir": str(tmp_path / "media"), "download_dir": str(tmp_path)}, headers=headers
        ).status_code == 200
        db = sqlite3.connect(app.state.settings.db_path)
        cur = db.execute(
            """INSERT INTO download_tasks (bangumi_id, raw_title, magnet_or_torrent, episode, status,
                                           organize_status, organized_path)
               VALUES (1, 'x', 'magnet:?', '01', 'organized', 'done', ?)""",
            (str(media),),
        )
        db.commit()
        db.close()
        assert client.post(f"/api/media/{cur.lastrowid}/play-link").status_code == 401  # 没登录拿不到地址
        url = client.post(f"/api/media/{cur.lastrowid}/play-link", headers=headers).json()["url"]
        assert client.get(url).status_code == 200  # 播放器不带口令也能读


@pytest.mark.parametrize(
    ("files", "episode", "expected"),
    [
        (["A - S01E05.mkv", "A - S01E15.mkv"], "5", "A - S01E05.mkv"),
        (["A - S01E05.mkv", "A - S01E15.mkv"], "15", "A - S01E15.mkv"),
        (["剧场版.mp4"], None, "剧场版.mp4"),
        (["A - S01E05.mkv", "A - S01E05.ass"], "05", "A - S01E05.mkv"),
        (["A - S01E05.mkv", "A - S01E06.mkv"], None, None),
        (["A - S01E05.mkv", "A - S01E06.mkv"], "07", None),
    ],
)
def test_find_episode_file(tmp_path, files, episode, expected):
    for name in files:
        (tmp_path / name).write_bytes(b"x")
    found = find_episode_file(tmp_path, episode)
    assert (found.name if found else None) == expected
