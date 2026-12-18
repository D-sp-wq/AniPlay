from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import PROJECT_ROOT, Settings


def test_defaults_are_local_only():
    settings = Settings(_env_file=None)
    assert settings.host == "127.0.0.1"
    assert settings.proxy is None
    assert settings.data_dir == (PROJECT_ROOT / "data").resolve()
    assert settings.db_path == settings.data_dir / "aniplay.db"


def test_relative_data_dir_resolves_against_project_root():
    settings = Settings(_env_file=None, data_dir=Path("my_data"))
    assert settings.data_dir == (PROJECT_ROOT / "my_data").resolve()


def test_absolute_data_dir_is_kept(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path)
    assert settings.data_dir == tmp_path.resolve()


def test_empty_proxy_means_no_proxy(monkeypatch):
    monkeypatch.setenv("ANIPLAY_PROXY", "  ")
    assert Settings(_env_file=None).proxy is None


def test_env_vars_override_defaults(monkeypatch):
    monkeypatch.setenv("ANIPLAY_PROXY", "http://127.0.0.1:7890")
    monkeypatch.setenv("ANIPLAY_PORT", "9000")
    settings = Settings(_env_file=None)
    assert settings.proxy == "http://127.0.0.1:7890"
    assert settings.port == 9000


def test_port_falls_back_to_homedroid_port(monkeypatch):
    # homedroid 部署只注入 PORT 和 HOST=0.0.0.0
    monkeypatch.setenv("PORT", "41234")
    monkeypatch.setenv("HOST", "0.0.0.0")
    settings = Settings(_env_file=None)
    assert settings.port == 41234
    assert settings.host == "127.0.0.1"  # HOST 被故意忽略


def test_aniplay_port_wins_over_port(monkeypatch):
    monkeypatch.setenv("PORT", "41234")
    monkeypatch.setenv("ANIPLAY_PORT", "9000")
    assert Settings(_env_file=None).port == 9000


def test_empty_data_dir_means_default(monkeypatch):
    monkeypatch.setenv("ANIPLAY_DATA_DIR", "")
    assert Settings(_env_file=None).data_dir == (PROJECT_ROOT / "data").resolve()


@pytest.mark.parametrize("value", ["127.0.0.1:7890", "ftp://x:1"])
def test_proxy_without_valid_scheme_is_rejected(value):
    with pytest.raises(ValidationError, match="ANIPLAY_PROXY"):
        Settings(_env_file=None, proxy=value)


def test_proxy_is_stripped():
    assert Settings(_env_file=None, proxy=" http://127.0.0.1:7890 ").proxy == "http://127.0.0.1:7890"


@pytest.mark.parametrize("field,value", [("http_timeout", 0), ("port", 70000)])
def test_out_of_range_numbers_are_rejected(field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


def test_quoted_windows_backslash_path_is_rejected(tmp_path):
    env = tmp_path / ".env"
    # 文件内容为：ANIPLAY_DATA_DIR="D:\AniPlay\new\tv"（双引号里的 \n、\t 会被转义）
    env.write_text('ANIPLAY_DATA_DIR="D:\\AniPlay\\new\\tv"\n', encoding="utf-8")
    with pytest.raises(ValidationError, match="控制字符"):
        Settings(_env_file=env)


def test_env_file_with_utf8_bom_is_read(tmp_path):
    env = tmp_path / ".env"
    env.write_text("ANIPLAY_PORT=9100\n", encoding="utf-8-sig")
    assert Settings(_env_file=env).port == 9100


def test_env_file_in_the_data_directory_is_read_and_wins_over_backend_env(tmp_path, monkeypatch):
    """手机上重新部署会覆盖代码目录（backend/.env 会丢），数据目录里的 .env 要能保住监听地址等设置。"""
    from app import config

    backend_env = tmp_path / "backend.env"
    data_env = tmp_path / "data.env"
    backend_env.write_text("ANIPLAY_HOST=127.0.0.5\nANIPLAY_POLL_INTERVAL_MINUTES=45\n", encoding="utf-8")
    data_env.write_text("ANIPLAY_HOST=0.0.0.0\n", encoding="utf-8")
    monkeypatch.delenv("ANIPLAY_HOST", raising=False)
    monkeypatch.delenv("ANIPLAY_POLL_INTERVAL_MINUTES", raising=False)
    loaded = config.Settings(_env_file=(backend_env, data_env))
    assert loaded.host == "0.0.0.0"  # 数据目录的优先
    assert loaded.poll_interval_minutes == 45  # 没被覆盖的仍然来自 backend/.env
    # 默认的配置文件列表里确实包含数据目录里的 .env
    assert config.Settings.model_config["env_file"][-1].name == ".env"
