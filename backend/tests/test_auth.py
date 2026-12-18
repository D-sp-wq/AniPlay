import sqlite3

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

PASSCODE = "correct-horse"


def make_app(tmp_path, **overrides):
    settings = Settings(_env_file=None, data_dir=tmp_path, auth_disabled=False, **overrides)
    return create_app(settings), settings


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def setup_token(client: TestClient, passcode: str = PASSCODE) -> str:
    response = client.post("/api/auth/setup", json={"passcode": passcode})
    assert response.status_code == 200
    return response.json()["token"]


def test_everything_is_locked_until_a_passcode_is_set(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:  # TestClient 来自 127.0.0.1 之类的本机地址，同样要校验
        response = client.get("/api/downloads")
        assert response.status_code == 401
        assert response.json()["code"] == "setup_required"
        # 健康检查和口令状态不需要口令
        assert client.get("/api/health").status_code == 200
        status = client.get("/api/auth/status").json()
        assert status == {
            "configured": False,
            "authenticated": False,
            "disabled": False,
            "from_env": False,
            "open_mode": False,
        }


def test_setup_then_token_unlocks_api(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        token = setup_token(client)

        assert client.get("/api/settings").status_code == 401
        assert client.get("/api/settings", headers=bearer(token)).status_code == 200
        assert client.get("/api/auth/status", headers=bearer(token)).json()["authenticated"] is True


def test_missing_or_wrong_token_is_rejected(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        setup_token(client)

        missing = client.get("/api/settings")
        assert missing.status_code == 401
        assert missing.json()["code"] == "unauthorized"
        assert client.get("/api/settings", headers=bearer("wrong")).status_code == 401
        # 直接把口令当令牌用也不行
        assert client.get("/api/settings", headers=bearer(PASSCODE)).status_code == 401
        # 令牌不能放在 URL 参数里
        token = client.post("/api/auth/login", json={"passcode": PASSCODE}).json()["token"]
        assert client.get(f"/api/settings?token={token}").status_code == 401
        # 非 Bearer 方案不接受
        assert (
            client.get("/api/settings", headers={"Authorization": f"Basic {token}"}).status_code
            == 401
        )


def test_unknown_api_paths_also_require_login(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        setup_token(client)
        assert client.get("/api/does-not-exist").status_code == 401
        assert client.delete("/api/downloads/1").status_code == 401
        assert client.post("/api/downloads", json={}).status_code == 401


def test_setup_validates_and_only_works_once(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        too_short = client.post("/api/auth/setup", json={"passcode": "12345"})
        assert too_short.status_code == 422
        assert "6" in too_short.json()["detail"]
        assert client.get("/api/auth/status").json()["configured"] is False

        setup_token(client)
        again = client.post("/api/auth/setup", json={"passcode": "another-pass"})
        assert again.status_code == 409  # 不能被别人覆盖
        assert client.post("/api/auth/login", json={"passcode": "another-pass"}).status_code == 401


def test_login_requires_the_right_passcode(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        no_setup = client.post("/api/auth/login", json={"passcode": PASSCODE})
        assert no_setup.status_code == 409

        token = setup_token(client)
        assert client.post("/api/auth/login", json={"passcode": "nope-nope"}).status_code == 401
        ok = client.post("/api/auth/login", json={"passcode": PASSCODE})
        assert ok.status_code == 200
        assert ok.json()["token"] == token


def test_login_is_rate_limited_after_repeated_failures(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        setup_token(client)
        for _ in range(5):
            assert client.post("/api/auth/login", json={"passcode": "bad-guess"}).status_code == 401
        blocked = client.post("/api/auth/login", json={"passcode": "bad-guess"})
        assert blocked.status_code == 429
        # 被拦住期间连正确口令也暂时不能登录
        assert client.post("/api/auth/login", json={"passcode": PASSCODE}).status_code == 429


def test_change_passcode_invalidates_old_token(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        old_token = setup_token(client)

        assert client.put(
            "/api/auth/passcode",
            json={"current_passcode": PASSCODE, "new_passcode": "brand-new-pass"},
        ).status_code == 401  # 没登录

        wrong = client.put(
            "/api/auth/passcode",
            headers=bearer(old_token),
            json={"current_passcode": "not-it-at-all", "new_passcode": "brand-new-pass"},
        )
        assert wrong.status_code == 401

        short = client.put(
            "/api/auth/passcode",
            headers=bearer(old_token),
            json={"current_passcode": PASSCODE, "new_passcode": "abc"},
        )
        assert short.status_code == 422

        changed = client.put(
            "/api/auth/passcode",
            headers=bearer(old_token),
            json={"current_passcode": PASSCODE, "new_passcode": "brand-new-pass"},
        )
        assert changed.status_code == 200
        new_token = changed.json()["token"]

        assert new_token != old_token
        assert client.get("/api/settings", headers=bearer(old_token)).status_code == 401
        assert client.get("/api/settings", headers=bearer(new_token)).status_code == 200
        assert client.post("/api/auth/login", json={"passcode": PASSCODE}).status_code == 401
        assert client.post("/api/auth/login", json={"passcode": "brand-new-pass"}).status_code == 200


def test_passcode_survives_restart_and_is_stored_hashed(tmp_path):
    app, settings = make_app(tmp_path)
    with TestClient(app) as client:
        token = setup_token(client)

    # 明文口令不能出现在数据库里
    with sqlite3.connect(settings.db_path) as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    stored = dict(rows)
    assert stored["auth_passcode_hash"].startswith("pbkdf2_sha256$")
    assert all(PASSCODE not in str(value) for value in stored.values())

    # 重新启动一个应用实例：口令和令牌仍然有效
    app2, _ = make_app(tmp_path)
    with TestClient(app2) as client2:
        assert client2.get("/api/auth/status").json()["configured"] is True
        assert client2.get("/api/settings", headers=bearer(token)).status_code == 200
        assert client2.post("/api/auth/setup", json={"passcode": "takeover-pass"}).status_code == 409


def test_passcode_never_leaks_through_settings_api(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        token = setup_token(client)
        body = client.get("/api/settings", headers=bearer(token)).text
        assert PASSCODE not in body
        assert "pbkdf2" not in body
        # 通过设置接口也写不进口令哈希
        client.put(
            "/api/settings",
            headers=bearer(token),
            json={"auth_passcode_hash": "x", "qb_username": "someone"},
        )
        assert client.post("/api/auth/login", json={"passcode": PASSCODE}).status_code == 200


def test_passcode_from_environment_takes_precedence(tmp_path):
    app, _ = make_app(tmp_path, passcode="env-passcode")
    with TestClient(app) as client:
        status = client.get("/api/auth/status").json()
        assert status["configured"] is True
        assert status["from_env"] is True

        assert client.post("/api/auth/setup", json={"passcode": "other-pass"}).status_code == 409
        assert client.post("/api/auth/login", json={"passcode": "wrong-pass"}).status_code == 401
        login = client.post("/api/auth/login", json={"passcode": "env-passcode"})
        assert login.status_code == 200
        token = login.json()["token"]
        assert client.get("/api/settings", headers=bearer(token)).status_code == 200

        change = client.put(
            "/api/auth/passcode",
            headers=bearer(token),
            json={"current_passcode": "env-passcode", "new_passcode": "something-else"},
        )
        assert change.status_code == 409

    # 重启后令牌仍然有效（环境变量没变）
    app2, _ = make_app(tmp_path, passcode="env-passcode")
    with TestClient(app2) as client2:
        assert client2.get("/api/settings", headers=bearer(token)).status_code == 200


def test_env_passcode_too_short_is_rejected_at_startup():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(_env_file=None, passcode="123")


def test_frontend_files_and_cors_preflight_stay_public(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>aniplay</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    app, _ = make_app(tmp_path / "data", frontend_dir=dist)

    with TestClient(app) as client:
        setup_token(client)
        # 页面本身要能打开，才能让人输入口令
        assert client.get("/").status_code == 200
        assert client.get("/assets/app.js").status_code == 200
        assert client.get("/some/spa/route").status_code == 200

        preflight = client.options(
            "/api/downloads",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert preflight.status_code == 200

        # 401 响应也带跨域头，前端才能读到错误信息
        denied = client.get("/api/downloads", headers={"Origin": "http://127.0.0.1:5173"})
        assert denied.status_code == 401
        assert denied.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"


def test_auth_disabled_flag_skips_checks(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path, auth_disabled=True)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/settings").status_code == 200
        assert client.get("/api/auth/status").json()["authenticated"] is True


def test_skip_passcode_opens_the_api_and_survives_restart(tmp_path):
    app, settings = make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/downloads").status_code == 401
        status = client.post("/api/auth/skip").json()
        assert status["open_mode"] is True and status["authenticated"] is True
        assert client.get("/api/downloads").status_code == 200
    # 重启后仍然是开放模式
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/downloads").status_code == 200


def test_passcode_can_be_set_after_skipping_and_then_locks(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        client.post("/api/auth/skip")
        token = setup_token(client)
        status = client.get("/api/auth/status").json()
        assert status["open_mode"] is False and status["configured"] is True
        assert client.get("/api/downloads").status_code == 401
        assert client.get("/api/downloads", headers=bearer(token)).status_code == 200
        # 已有口令后不能再跳过
        assert client.post("/api/auth/skip").status_code == 409


def test_other_websites_cannot_write_but_same_origin_and_extra_origins_can(tmp_path):
    app, _ = make_app(tmp_path, cors_origins="http://192.168.0.2:5173")
    with TestClient(app, base_url="http://phone.lan:8001") as client:
        token = setup_token(client)
        auth = bearer(token)
        evil = {**auth, "Origin": "http://evil.example"}
        assert client.post("/api/auth/skip", headers=evil).status_code == 403
        assert client.put("/api/settings", json={"auto_organize": False}, headers=evil).json()["code"] == "bad_origin"
        # 同源（页面就是手机自己提供的）和白名单里的来源正常
        same = {**auth, "Origin": "http://phone.lan:8001"}
        assert client.put("/api/settings", json={"auto_organize": False}, headers=same).status_code == 200
        extra = {**auth, "Origin": "http://192.168.0.2:5173"}
        assert client.put("/api/settings", json={"auto_organize": True}, headers=extra).status_code == 200
        # 读取不受这条限制（浏览器自己会因为没有跨域头而读不到内容）；没有 Origin 的工具（curl、桌面端）也正常
        assert client.get("/api/settings", headers={**auth, "Origin": "http://evil.example"}).status_code == 200


def test_unknown_domains_and_cross_site_fetches_are_rejected(tmp_path):
    """域名重绑定：攻击者的域名解析到手机的 IP，Origin 和 Host 一致，但 Host 不是我们认识的。"""
    app, _ = make_app(tmp_path, allowed_hosts="phone.example.org")
    with TestClient(app, base_url="http://evil.com:8000") as client:
        resp = client.get("/api/health")
        assert resp.status_code == 403 and resp.json()["code"] == "bad_host"
        assert client.post("/api/auth/skip", headers={"Origin": "http://evil.com:8000"}).status_code == 403
    with TestClient(app, base_url="http://phone.example.org:8001") as client:
        assert client.get("/api/health").status_code == 200  # 白名单里的域名
    for host in ("http://192.168.1.100:8001", "http://localhost:8001", "http://myphone:8001", "http://phone.tailnet.ts.net"):
        with TestClient(app, base_url=host) as client:
            assert client.get("/api/health").status_code == 200, host
    with TestClient(app, base_url="http://192.168.1.100:8001") as client:
        resp = client.post("/api/auth/skip", headers={"Sec-Fetch-Site": "cross-site"})
        assert resp.status_code == 403 and resp.json()["code"] == "bad_origin"


def test_allow_listed_origin_may_write_even_when_the_browser_says_cross_site(tmp_path):
    app, _ = make_app(tmp_path, cors_origins="http://192.168.0.5:5173")
    with TestClient(app, base_url="http://192.168.1.100:8001") as client:
        token = setup_token(client)
        headers = {**bearer(token), "Origin": "http://192.168.0.5:5173", "Sec-Fetch-Site": "cross-site"}
        assert client.put("/api/settings", json={"auto_organize": False}, headers=headers).status_code == 200
        bad = {**bearer(token), "Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"}
        assert client.put("/api/settings", json={"auto_organize": True}, headers=bad).status_code == 403
        # 畸形的 Host / Origin 得到 403 而不是 500
        assert client.get("/api/health", headers={"Host": "[::1"}).status_code == 403
        assert client.put("/api/settings", json={}, headers={**bearer(token), "Origin": "http://[::1"}).status_code == 403
