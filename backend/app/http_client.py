"""所有对外 HTTP 请求共用的客户端。

统一在这里设置超时、代理和 User-Agent，业务代码不需要各自处理。
服务启动时创建一次（见 main.py 的 lifespan），关闭时释放。
"""

import httpx
from fastapi import Request

from app.config import Settings


def create_http_client(settings: Settings) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.http_timeout),
        proxy=settings.proxy,
        headers={"User-Agent": settings.user_agent},
        follow_redirects=True,
        # 只认 ANIPLAY_PROXY，不读取系统代理和 HTTP(S)_PROXY 等环境变量
        trust_env=False,
    )


def get_http_client(request: Request) -> httpx.AsyncClient:
    """FastAPI 依赖：在接口函数里通过 Depends(get_http_client) 拿到共享客户端。"""
    return request.app.state.http_client
