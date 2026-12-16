import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import list_migrations
from app.main import create_app


def test_health_reports_ok_and_creates_database(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    app = create_app(settings)

    with TestClient(app) as client:  # with 会触发启动流程（建库、创建 HTTP 客户端）
        response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["schema_version"] == list_migrations()[-1][0]
    assert settings.db_path.exists()


def test_shared_http_client_uses_settings(tmp_path):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        http_timeout=3,
        user_agent="AniPlay-test",
    )
    app = create_app(settings)

    with TestClient(app):
        client = app.state.http_client
        assert client.timeout.connect == 3
        assert client.headers["User-Agent"] == "AniPlay-test"
    assert client.is_closed  # 服务关闭后客户端已释放


def test_http_client_uses_proxy_only_from_settings(tmp_path, monkeypatch):
    # 系统环境里的代理变量应被忽略
    monkeypatch.setenv("HTTPS_PROXY", "http://10.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "socks5://10.0.0.1:9")
    url = httpx.URL("https://api.bgm.tv")

    no_proxy = create_app(Settings(_env_file=None, data_dir=tmp_path))
    with TestClient(no_proxy):
        transport = no_proxy.state.http_client._transport_for_url(url)
        assert transport is no_proxy.state.http_client._transport  # 直连

    with_proxy = create_app(
        Settings(_env_file=None, data_dir=tmp_path, proxy="http://127.0.0.1:7890")
    )
    with TestClient(with_proxy):
        client = with_proxy.state.http_client
        assert client._transport_for_url(url) is not client._transport  # 走代理
