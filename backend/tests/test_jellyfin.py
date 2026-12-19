"""Jellyfin 联动测试：用假的 Jellyfin（httpx MockTransport），不访问任何网络。"""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers import jellyfin as jellyfin_router
from app.services import organize_service
from app.services.jellyfin import (
    JellyfinClient,
    JellyfinError,
    notify_library_changed,
    path_covers,
    path_inside,
)

KEY = "test-key-123"


class FakeJellyfin:
    """记录收到的请求，并维护一份媒体库列表。"""

    def __init__(self):
        self.libraries: list[dict] = []
        self.requests: list[tuple[str, str, dict]] = []
        self.status_override: int | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path, dict(request.url.params)))
        if self.status_override:
            return httpx.Response(self.status_override)
        if f'Token="{KEY}"' not in request.headers.get("Authorization", ""):
            return httpx.Response(401)
        path, method = request.url.path, request.method
        if path == "/System/Info":
            return httpx.Response(200, json={"ServerName": "MyPhone", "Version": "12.3.0"})
        if path == "/Library/VirtualFolders" and method == "GET":
            return httpx.Response(200, json=self.libraries)
        if path == "/Library/VirtualFolders" and method == "POST":
            body = json.loads(request.content)
            self.libraries.append(
                {
                    "Name": request.url.params["name"],
                    "CollectionType": request.url.params.get("collectionType"),
                    "Locations": [p["Path"] for p in body["LibraryOptions"]["PathInfos"]],
                }
            )
            return httpx.Response(204)
        if path == "/Library/VirtualFolders" and method == "DELETE":
            name = request.url.params["name"]
            self.libraries = [lib for lib in self.libraries if lib["Name"] != name]
            return httpx.Response(204)
        if path == "/Library/Refresh":
            return httpx.Response(204)
        return httpx.Response(404)

    def client(self, url="http://jf.local:8096", key=KEY) -> JellyfinClient:
        return JellyfinClient(url, key, transport=httpx.MockTransport(self.handler))


def lib(name, *paths, kind="tvshows"):
    return {"Name": name, "CollectionType": kind, "Locations": list(paths)}


def test_path_helpers():
    assert path_covers("/media", "/media/Anime")
    assert path_covers("/media/Anime/", "/media/Anime")
    assert not path_covers("/media/Anime", "/media")
    assert not path_covers("/media/Animes", "/media/Anime")
    assert path_inside("/media/Downloads", "/media/Downloads")
    assert path_inside("/media/Downloads/x", "/media/Downloads")
    assert not path_inside("/media", "/media/Downloads")


async def test_client_test_connection_and_libraries():
    fake = FakeJellyfin()
    fake.libraries = [lib("Anime", "/media/Anime")]
    client = fake.client()
    assert await client.test_connection() == "MyPhone 12.3.0"
    [library] = await client.list_libraries()
    assert library.name == "Anime" and library.paths == ["/media/Anime"]


@pytest.mark.parametrize(
    ("status", "expected"),
    [(401, "API 密钥"), (403, "权限"), (500, "HTTP 500")],
)
async def test_client_error_messages(status, expected):
    fake = FakeJellyfin()
    fake.status_override = status
    with pytest.raises(JellyfinError, match=expected):
        await fake.client().test_connection()


async def test_client_without_key_does_not_call_the_network():
    fake = FakeJellyfin()
    client = fake.client(key="")
    with pytest.raises(JellyfinError, match="API 密钥"):
        await client.refresh()
    assert fake.requests == []
    assert await notify_library_changed(client) is None  # 没设置就什么也不做
    assert fake.requests == []


async def test_notify_never_raises():
    fake = FakeJellyfin()
    fake.status_override = 500
    message = await notify_library_changed(fake.client())
    assert message and "HTTP 500" in message

    def broken(request):
        raise httpx.ConnectError("refused")

    down = JellyfinClient("http://jf.local", KEY, transport=httpx.MockTransport(broken))
    assert "无法连接" in await notify_library_changed(down)


async def test_notify_calls_library_refresh():
    fake = FakeJellyfin()
    assert await notify_library_changed(fake.client()) is None
    assert ("POST", "/Library/Refresh", {}) in fake.requests


@pytest.fixture
def env(tmp_path, monkeypatch):
    fake = FakeJellyfin()
    monkeypatch.setattr(
        jellyfin_router, "JellyfinClient", lambda url, key: fake.client(url=url, key=key)
    )
    app = create_app(Settings(_env_file=None, data_dir=tmp_path / "data"))
    with TestClient(app) as client:
        yield type("Env", (), {"app": app, "client": client, "fake": fake})


def configure(env, key=KEY):
    resp = env.client.put("/api/settings", json={"jellyfin_api_key": key})
    assert resp.status_code == 200
    return resp.json()


def test_settings_hide_the_jellyfin_key(env):
    before = env.client.get("/api/settings").json()
    assert before["jellyfin_api_key_set"] is False and before["jellyfin_url"] == "http://127.0.0.1:8096"
    after = configure(env)
    assert after["jellyfin_api_key_set"] is True and KEY not in json.dumps(after)
    # 不带密钥的保存不会清掉它（地址没变时）；换了地址又没给新密钥就清掉，旧密钥不能发给新地址
    assert env.client.put("/api/settings", json={"jellyfin_url": "http://127.0.0.1:8096/"}).json()["jellyfin_api_key_set"] is True
    moved = env.client.put("/api/settings", json={"jellyfin_url": "http://jf:8096/"}).json()
    assert moved["jellyfin_api_key_set"] is False and moved["jellyfin_url"] == "http://jf:8096"
    # 换地址的同时给了新密钥则保留
    both = env.client.put("/api/settings", json={"jellyfin_url": "http://jf2:8096", "jellyfin_api_key": KEY}).json()
    assert both["jellyfin_api_key_set"] is True
    cleared = env.client.put("/api/settings", json={"clear_jellyfin_api_key": True}).json()
    assert cleared["jellyfin_api_key_set"] is False


def test_status_without_key(env):
    body = env.client.get("/api/jellyfin/status").json()
    assert body["configured"] is False and body["connected"] is False


def test_status_reports_libraries_and_flags(env):
    configure(env)
    env.fake.libraries = [
        lib("Anime", "/media/Anime"),
        lib("Downloads", "/media/Downloads"),
        lib("Photos", "/media/Photos", kind="homevideos"),
    ]
    body = env.client.get("/api/jellyfin/status").json()
    assert body["connected"] is True and body["server"] == "MyPhone 12.3.0"
    flags = {l["name"]: (l["covers_media_dir"], l["inside_download_dir"]) for l in body["libraries"]}
    assert flags == {"Anime": (True, False), "Downloads": (False, True), "Photos": (False, False)}
    assert body["media_library_ready"] is True


def test_status_with_wrong_key_is_readable_not_an_error(env):
    configure(env, key="wrong")
    body = env.client.get("/api/jellyfin/status").json()
    assert body["connected"] is False and "API 密钥" in body["message"]


def test_create_library_once(env):
    configure(env)
    first = env.client.post("/api/jellyfin/library")
    assert first.status_code == 200 and "已创建" in first.json()["message"]
    assert env.fake.libraries == [
        {"Name": "Anime", "CollectionType": "tvshows", "Locations": ["/media/Anime"]}
    ]
    again = env.client.post("/api/jellyfin/library")
    assert "不需要再创建" in again.json()["message"]
    assert len(env.fake.libraries) == 1


def test_create_library_not_needed_when_parent_folder_is_a_library(env):
    configure(env)
    env.fake.libraries = [lib("Everything", "/media")]
    assert "不需要再创建" in env.client.post("/api/jellyfin/library").json()["message"]
    assert len(env.fake.libraries) == 1


def test_create_library_refuses_name_clash(env):
    configure(env)
    env.fake.libraries = [lib("Anime", "/somewhere/else")]
    assert env.client.post("/api/jellyfin/library").status_code == 409


def test_remove_library_only_allowed_for_download_dir_libraries(env):
    configure(env)
    env.fake.libraries = [lib("Anime", "/media/Anime"), lib("Downloads", "/media/Downloads"), lib("Photos", "/media/Photos")]
    assert env.client.post("/api/jellyfin/library/remove", json={"name": "Anime"}).status_code == 400
    assert env.client.post("/api/jellyfin/library/remove", json={"name": "Photos"}).status_code == 400
    assert env.client.post("/api/jellyfin/library/remove", json={"name": "Nope"}).status_code == 404
    ok = env.client.post("/api/jellyfin/library/remove", json={"name": "Downloads"})
    assert ok.status_code == 200 and "没有动" in ok.json()["message"]
    assert [l["Name"] for l in env.fake.libraries] == ["Anime", "Photos"]


def test_manual_refresh_and_errors(env):
    configure(env)
    assert env.client.post("/api/jellyfin/refresh").status_code == 200
    env.fake.status_override = 500
    assert env.client.post("/api/jellyfin/refresh").status_code == 502


async def test_organize_notifies_jellyfin_without_failing_on_errors(tmp_path, monkeypatch):
    """整理成功后会通知 Jellyfin；Jellyfin 出错时整理结果仍是成功，只在说明里提示。"""
    from app.services import download_service
    from tests.test_organize_service import FakeQB, add_task, make_download, torrent

    calls: list[str] = []

    async def fake_notify(client):
        calls.append(client.base_url)
        return fail_with

    monkeypatch.setattr(organize_service, "notify_library_changed", fake_notify)

    events: list = []
    qb = FakeQB(events)
    monkeypatch.setattr(download_service, "build_qb", lambda _s: qb)
    app = create_app(Settings(_env_file=None, data_dir=tmp_path / "data"))
    with TestClient(app) as client:
        media, dl = tmp_path / "Anime", tmp_path / "dl"
        client.put("/api/settings", json={"media_dir": str(media), "download_dir": str(dl), "jellyfin_url": "http://jf:8096"})
        env = type("E", (), {"db": app.state.settings.db_path, "dl": dl})
        for fail_with, expect in ((None, "已整理到"), ("无法连接 Jellyfin", "通知 Jellyfin 刷新失败")):
            file = make_download(env, name=f"[G] 某番 - 0{1 if fail_with is None else 2} [1080p].mkv")
            qb.torrents = [torrent(file)]
            task_id = add_task(env, raw_title=file.name, episode="01" if fail_with is None else "02",
                               info_hash="a" * 40 if fail_with is None else "b" * 40,
                               external_gid="a" * 40 if fail_with is None else "b" * 40)
            qb.torrents[0].gid = "a" * 40 if fail_with is None else "b" * 40
            outcome = await organize_service.organize_task(app, task_id)
            assert outcome.status == "done" and expect in outcome.message
    assert calls == ["http://jf:8096", "http://jf:8096"]


def test_mixed_library_is_not_removable(env):
    configure(env)
    env.fake.libraries = [lib("Mixed", "/media/Downloads", "/media/Photos")]
    assert not env.client.get("/api/jellyfin/status").json()["libraries"][0]["inside_download_dir"]
    assert env.client.post("/api/jellyfin/library/remove", json={"name":"Mixed"}).status_code == 400
    assert len(env.fake.libraries) == 1
