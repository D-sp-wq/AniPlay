import os

import httpx
import pytest

from app.config import get_settings
from app.services import subject_matching


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    """每个测试前清掉本机的 ANIPLAY_*、PORT 环境变量和配置缓存，测试结果不受开发者本机环境影响。"""
    for key in [k for k in os.environ if k.startswith("ANIPLAY_") or k == "PORT"]:
        monkeypatch.delenv(key)
    # 除专门测试口令的用例外，其他测试默认关闭口令校验
    monkeypatch.setenv("ANIPLAY_AUTH_DISABLED", "true")
    # 测试里不启动后台定时任务，需要时由用例直接调用整理函数
    monkeypatch.setenv("ANIPLAY_SCHEDULER_ENABLED", "false")
    get_settings.cache_clear()

    # 测试不访问 Bangumi；需要比对资料的用例自己换掉这个函数
    async def offline(*_args):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(subject_matching, "_fetch_info", offline)
    yield
    get_settings.cache_clear()
