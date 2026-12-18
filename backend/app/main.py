"""AniPlay 后端入口。

启动方式（在 backend/ 目录下，Mac / Windows 相同）：
    uv run python -m app.main
启动后打开 http://127.0.0.1:8000/docs 可查看并调试所有接口。
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import Settings, get_settings
from app.database import init_db
from app.http_client import create_http_client
from app.routers import anime, calendar, downloads, health, resources, settings as settings_router, subscriptions
from app.services.bangumi import RefreshGuard

logger = logging.getLogger("aniplay")


def create_app(settings: Settings | None = None) -> FastAPI:
    """创建 FastAPI 应用。测试时可传入自定义配置。"""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        version = await init_db(settings.db_path)
        logger.info("数据库就绪：%s（版本 %d）", settings.db_path, version)
        app.state.http_client = create_http_client(settings)
        try:
            yield
        finally:
            await app.state.http_client.aclose()

    app = FastAPI(title="AniPlay", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.settings = settings
    # 防止重复请求 Bangumi：同时只刷新一次，失败后短时间内不反复重试
    app.state.calendar_guard = RefreshGuard()
    app.include_router(health.router)
    app.include_router(calendar.router)
    app.include_router(anime.router)
    app.include_router(resources.router)
    app.include_router(downloads.router)
    app.include_router(subscriptions.router)
    app.include_router(settings_router.router)
    _mount_frontend(app, settings)
    return app


def _mount_frontend(app: FastAPI, settings: Settings) -> None:
    """如果存在前端构建产物（index.html），由 FastAPI 直接托管，实现单进程运行。"""
    frontend_dir = settings.resolve_frontend_dir()
    if frontend_dir is None:
        return

    resolved_root = frontend_dir.resolve()
    assets_dir = resolved_root / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="frontend-assets")

    index_file = resolved_root / "index.html"

    @app.get("/", include_in_schema=False)
    async def serve_index() -> FileResponse:
        return FileResponse(index_file)

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (resolved_root / full_path).resolve()
        if candidate.is_file() and candidate.is_relative_to(resolved_root):
            return FileResponse(candidate)
        return FileResponse(index_file)


def run() -> None:
    # 在这里（而不是导入模块时）读取配置，测试导入本模块时不会受本机 .env 影响
    settings = get_settings()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if settings.host not in ("127.0.0.1", "localhost", "::1"):
        logger.warning(
            "服务正在监听 %s，局域网内其他设备可以访问。目前还没有访问口令，请只在可信网络中使用。",
            settings.host,
        )
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    run()
