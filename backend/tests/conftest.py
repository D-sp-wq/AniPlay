import os

import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    """每个测试前清掉本机的 ANIPLAY_* 环境变量和配置缓存，测试结果不受开发者本机环境影响。"""
    for key in [k for k in os.environ if k.startswith("ANIPLAY_")]:
        monkeypatch.delenv(key)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
