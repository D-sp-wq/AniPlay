"""FastAPI 托管前端静态文件测试。"""

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_serves_built_frontend_and_keeps_api_404(tmp_path):
    data_dir = tmp_path / "data"
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>AniPlay UI</body></html>", encoding="utf-8")
    (dist_dir / "favicon.svg").write_text("<svg></svg>", encoding="utf-8")
    (dist_dir / "assets" / "app.js").write_text("console.log('ok')", encoding="utf-8")

    # 放一个目录外的敏感文件，确认不会被路径穿越读取
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")

    app = create_app(Settings(data_dir=data_dir, frontend_dir=dist_dir))
    with TestClient(app) as client:
        r_index = client.get("/")
        assert r_index.status_code == 200
        assert "AniPlay UI" in r_index.text

        r_fav = client.get("/favicon.svg")
        assert r_fav.status_code == 200
        assert "<svg>" in r_fav.text

        r_asset = client.get("/assets/app.js")
        assert r_asset.status_code == 200
        assert "console.log" in r_asset.text

        r_api_missing = client.get("/api/nonexistent")
        assert r_api_missing.status_code == 404
        assert r_api_missing.json() == {"detail": "Not Found"}

        r_traversal = client.get("/../secret.txt")
        assert "secret" not in r_traversal.text


def test_serves_from_data_dir_frontend_fallback(tmp_path, monkeypatch):
    import app.config as config_module

    # 模拟仓库里没有 frontend/dist，回退到 data_dir/frontend
    monkeypatch.setattr(config_module, "PROJECT_ROOT", tmp_path / "empty_repo")
    data_dir = tmp_path / "data"
    (data_dir / "frontend").mkdir(parents=True)
    (data_dir / "frontend" / "index.html").write_text("<html>DataDir UI</html>", encoding="utf-8")

    app = create_app(Settings(data_dir=data_dir))
    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert "DataDir UI" in r.text


def test_without_frontend_dir_api_still_works(tmp_path, monkeypatch):
    import app.config as config_module

    monkeypatch.setattr(config_module, "PROJECT_ROOT", tmp_path / "empty_repo")
    app = create_app(Settings(data_dir=tmp_path / "data"))
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/").status_code == 404


def test_assets_cached_long_index_revalidated_and_gzip(tmp_path):
    data_dir = tmp_path / "data"
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html>UI</html>", encoding="utf-8")
    (dist_dir / "assets" / "index-abc123.js").write_text("console.log('x');" * 500, encoding="utf-8")

    app = create_app(Settings(data_dir=data_dir, frontend_dir=dist_dir))
    with TestClient(app) as client:
        r_asset = client.get("/assets/index-abc123.js", headers={"Accept-Encoding": "gzip"})
        assert r_asset.status_code == 200
        assert "immutable" in r_asset.headers["cache-control"]
        assert r_asset.headers.get("content-encoding") == "gzip"
        assert "console.log" in r_asset.text  # 客户端能正常解压

        # 带 ETag 再问一次：没变化时回 304，且仍带长期缓存头
        r_again = client.get("/assets/index-abc123.js", headers={"If-None-Match": r_asset.headers["etag"]})
        assert r_again.status_code == 304

        for path in ("/", "/some/spa/route"):
            r_index = client.get(path)
            assert r_index.status_code == 200
            assert r_index.headers["cache-control"] == "no-cache"

        # 接口响应也能被压缩后正常读取
        r_health = client.get("/api/health", headers={"Accept-Encoding": "gzip"})
        assert r_health.json()["status"] == "ok"
