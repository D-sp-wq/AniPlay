"""Phase 2 路由与数据库迁移测试（设置、追番订阅、下载任务去重与控制）。"""

from fastapi.testclient import TestClient

import app.main as main_module
from app.config import Settings
from app.services.downloaders import QBittorrentDownloader, TorrentStatus


def test_settings_password_is_masked_and_preserved(tmp_path):
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        r0 = client.get("/api/settings")
        assert r0.status_code == 200
        assert r0.json()["qb_password_set"] is False
        assert "qb_password" not in r0.json()

        r1 = client.put(
            "/api/settings",
            json={
                "qb_url": "http://127.0.0.1:8081/",
                "qb_username": "admin",
                "qb_password": "my-secret-password",
                "upload_limit_kbps": 128,
            },
        )
        assert r1.status_code == 200
        body = r1.json()
        assert body["qb_url"] == "http://127.0.0.1:8081"
        assert body["qb_password_set"] is True
        assert "qb_password" not in body
        assert body["upload_limit_kbps"] == 128


def test_subscriptions_crud(tmp_path):
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        r_create = client.post(
            "/api/subscriptions",
            json={
                "bangumi_id": 400602,
                "title": "葬送的芙莉莲",
                "subgroup_filter": "ANi",
                "resolution_filter": "1080p",
            },
        )
        assert r_create.status_code == 201
        sub = r_create.json()
        assert sub["bangumi_id"] == 400602
        assert sub["enabled"] is True

        # 重复订阅返回 409
        r_dup = client.post(
            "/api/subscriptions",
            json={"bangumi_id": 400602, "title": "葬送的芙莉莲"},
        )
        assert r_dup.status_code == 409

        # 更新开关与规则
        r_patch = client.patch(
            f"/api/subscriptions/{sub['id']}",
            json={"enabled": False, "subgroup_filter": "LoliHouse"},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["enabled"] is False
        assert r_patch.json()["subgroup_filter"] == "LoliHouse"

        # 列表包含该订阅
        r_list = client.get("/api/subscriptions")
        assert len(r_list.json()) == 1

        # 删除订阅
        r_del = client.delete(f"/api/subscriptions/{sub['id']}")
        assert r_del.status_code == 200
        assert client.get("/api/subscriptions").json() == []


def test_downloads_dedup_and_live_merge(tmp_path, monkeypatch):
    added_urls: list[str] = []
    fake_hash = "abcdef1234567890abcdef1234567890abcdef12"

    async def fake_add(self, magnet_or_torrent, save_path="", upload_limit_kbps=0, torrent_file=None):
        added_urls.append(magnet_or_torrent)

    async def fake_list(self, category="aniplay"):
        return [
            TorrentStatus(
                gid=fake_hash,
                name="葬送的芙莉莲 - 28",
                state="downloading",
                progress=0.45,
                size_bytes=500_000_000,
                dlspeed=2_500_000,
                upspeed=0,
                save_path="/media/Downloads",
                category="aniplay",
            )
        ]

    async def fake_pause(self, hashes):
        return None

    async def fake_resume(self, hashes):
        return None

    async def fake_delete(self, hashes, delete_files=False):
        return None

    monkeypatch.setattr(QBittorrentDownloader, "add_torrent", fake_add)
    monkeypatch.setattr(QBittorrentDownloader, "list_torrents", fake_list)
    monkeypatch.setattr(QBittorrentDownloader, "pause", fake_pause)
    monkeypatch.setattr(QBittorrentDownloader, "resume", fake_resume)
    monkeypatch.setattr(QBittorrentDownloader, "delete", fake_delete)

    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        magnet = f"magnet:?xt=urn:btih:{fake_hash}&dn=test"
        r1 = client.post(
            "/api/downloads",
            json={
                "raw_title": "[ANi] 葬送的芙莉莲 - 28 [1080p]",
                "magnet_or_torrent": magnet,
                "bangumi_id": 400602,
                "episode": "28",
            },
        )
        assert r1.status_code == 201
        task = r1.json()
        assert task["info_hash"] == fake_hash
        assert len(added_urls) == 1

        # 相同 info_hash 再次推送应被去重（409）
        r_dup = client.post(
            "/api/downloads",
            json={
                "raw_title": "[ANi] 葬送的芙莉莲 - 28 [1080p]",
                "magnet_or_torrent": magnet,
            },
        )
        assert r_dup.status_code == 409

        # 列表接口合并了 qBittorrent 实时进度与速度
        r_list = client.get("/api/downloads")
        assert r_list.status_code == 200
        list_body = r_list.json()
        assert list_body["qb_connected"] is True
        assert list_body["items"][0]["progress"] == 0.45
        assert list_body["items"][0]["dlspeed"] == 2_500_000

        # 暂停、恢复、删除
        assert client.post(f"/api/downloads/{task['id']}/pause").status_code == 200
        assert client.post(f"/api/downloads/{task['id']}/resume").status_code == 200
        assert client.delete(f"/api/downloads/{task['id']}").status_code == 200
        assert client.get("/api/downloads").json()["items"] == []


def test_rename_template_setting(tmp_path):
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        assert client.get("/api/settings").json()["rename_template"] == "{title} - S{season}E{episode}"
        ok = client.put("/api/settings", json={"rename_template": "{title} S{season}E{episode}"})
        assert ok.status_code == 200
        assert ok.json()["rename_template"] == "{title} S{season}E{episode}"
        # 不合格的模板被拒绝，原设置不变
        bad = client.put("/api/settings", json={"rename_template": "{title}"})
        assert bad.status_code == 422
        assert client.get("/api/settings").json()["rename_template"] == "{title} S{season}E{episode}"
        # 留空表示不修改
        client.put("/api/settings", json={"rename_template": "  "})
        assert client.get("/api/settings").json()["rename_template"] == "{title} S{season}E{episode}"


def test_task_missing_from_qb_is_reported_failed_not_stuck_downloading(tmp_path, monkeypatch):
    """qB 里没有这个任务（添加静默失败）时，几分钟后列表显示失败，而不是永远 0%。"""
    import sqlite3

    app = main_module.create_app(Settings(data_dir=tmp_path))

    async def no_torrents(self, category="aniplay"):
        return []

    monkeypatch.setattr(QBittorrentDownloader, "list_torrents", no_torrents)
    with TestClient(app) as client:
        db = sqlite3.connect(tmp_path / "aniplay.db")
        db.execute(
            "INSERT INTO download_tasks (raw_title, magnet_or_torrent, info_hash, downloader, status, created_at) "
            "VALUES ('old', 'x', 'a1', 'qbittorrent', 'downloading', datetime('now', '-10 minutes'))"
        )
        db.execute(
            "INSERT INTO download_tasks (raw_title, magnet_or_torrent, info_hash, downloader, status, created_at) "
            "VALUES ('fresh', 'x', 'b2', 'qbittorrent', 'downloading', datetime('now'))"
        )
        db.commit()
        db.close()
        items = {i["raw_title"]: i for i in client.get("/api/downloads").json()["items"]}
        assert items["old"]["status"] == "failed" and "qBittorrent" in items["old"]["error_message"]
        assert items["fresh"]["status"] == "downloading"


def test_settings_validation_and_password_not_sent_to_new_url(tmp_path, monkeypatch):
    app = main_module.create_app(Settings(data_dir=tmp_path))
    sent: list[tuple[str, str]] = []

    async def fake_test(self):
        sent.append((self.base_url, self.password))
        return "v5"

    monkeypatch.setattr(QBittorrentDownloader, "test_connection", fake_test)
    with TestClient(app) as client:
        assert client.put("/api/settings", json={"qb_password": "s3cret"}).status_code == 200
        # 目录必须是安全的完整路径
        for bad in ["relative/dir", "/", "/media/../etc", "C:\\"]:
            assert client.put("/api/settings", json={"media_dir": bad}).status_code == 422, bad
        assert client.put("/api/settings", json={"media_dir": "/media/Anime2"}).status_code == 200
        # 用保存的地址测试：用已保存的密码；换成别的地址：绝不能带上已保存的密码
        client.post("/api/settings/test-qb", json={})
        client.post("/api/settings/test-qb", json={"qb_url": "http://attacker.example:9999"})
        assert sent[0][1] == "s3cret"
        assert sent[1] == ("http://attacker.example:9999", "")


def test_changing_qb_address_clears_the_saved_password(tmp_path):
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        assert client.put("/api/settings", json={"qb_password": "s3cret"}).json()["qb_password_set"] is True
        same = client.put("/api/settings", json={"qb_url": client.get("/api/settings").json()["qb_url"]}).json()
        assert same["qb_password_set"] is True  # 地址没变，密码保留
        moved = client.put("/api/settings", json={"qb_url": "http://attacker:9"}).json()
        assert moved["qb_password_set"] is False  # 换了地址：旧密码不跟着走
        both = client.put("/api/settings", json={"qb_url": "http://nas:8080", "qb_password": "new"}).json()
        assert both["qb_password_set"] is True


def test_download_preferences_saved_and_validated(tmp_path):
    app = main_module.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        body = client.get("/api/settings").json()
        assert (body["pref_subtitle"], body["pref_resolution"], body["pref_subgroup"]) == ("简体", "1080p", "")

        ok = client.put(
            "/api/settings",
            json={"pref_subtitle": "繁体", "pref_resolution": "720p", "pref_subgroup": " 桜都字幕组 "},
        )
        assert ok.status_code == 200
        body = client.get("/api/settings").json()
        assert (body["pref_subtitle"], body["pref_resolution"], body["pref_subgroup"]) == ("繁体", "720p", "桜都字幕组")

        # 改一项不影响其他项；空字符串表示字幕组改回自动
        client.put("/api/settings", json={"pref_subgroup": ""})
        body = client.get("/api/settings").json()
        assert (body["pref_subtitle"], body["pref_subgroup"]) == ("繁体", "")

        assert client.put("/api/settings", json={"pref_subtitle": "日文"}).status_code == 422
        assert client.put("/api/settings", json={"pref_resolution": "480p"}).status_code == 422


def test_create_download_accepts_long_dmhy_magnet():
    from app.routers.downloads import CreateDownloadRequest

    magnet = "magnet:?xt=urn:btih:" + "a" * 40 + "&tr=" + "&tr=".join(["http://tracker.example/announce"] * 160)
    assert len(magnet) > 5000
    assert CreateDownloadRequest(raw_title="x", magnet_or_torrent=magnet).magnet_or_torrent == magnet
