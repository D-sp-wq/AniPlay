"""AniPlay 后端入口。

启动方式（在 backend/ 目录下，Mac / Windows 相同）：
    uv run python -m app.main
启动后打开 http://127.0.0.1:8000/docs 可查看并调试所有接口。
"""

import asyncio
import ipaddress
import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from pydantic import ValidationError
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.backup import backup_if_due
from app.config import Settings, get_settings
from app.database import init_db
from app.http_client import create_http_client
from app.routers import (
    anime,
    auth as auth_router,
    calendar,
    downloads,
    events as events_router,
    health,
    jellyfin as jellyfin_router,
    resources,
    settings as settings_router,
    subscriptions,
)
from app.routers.auth import extract_bearer_token
from app.services.auth import AuthManager
from app.services.bangumi import RefreshGuard
from app.services.organize_service import auto_organize_job
from app.services.resource_warmup import warmup_job
from app.services.subscription_service import poll_job
from app.timeutil import now_iso

logger = logging.getLogger("aniplay")

# 不需要口令就能访问的接口：健康检查（只返回版本号）和口令本身的设置/登录
_PUBLIC_API_PATHS = frozenset(
    {"/api/health", "/api/auth/status", "/api/auth/setup", "/api/auth/skip", "/api/auth/login"}
)
_STREAM_PATH_RE = re.compile(r"^/api/downloads/(\d+)/stream$")


def create_app(settings: Settings | None = None) -> FastAPI:
    """创建 FastAPI 应用。测试时可传入自定义配置。"""
    settings = settings or get_settings()

    async def tracked_organize(app: FastAPI) -> None:
        try:
            await auto_organize_job(app)
        finally:
            app.state.job_runs["organize"] = now_iso()

    async def backup_job(app: FastAPI) -> None:
        try:
            await asyncio.to_thread(backup_if_due, settings.db_path)
        except Exception:  # noqa: BLE001 — 备份失败不能影响别的
            logger.exception("定时备份出错")

    async def tracked_poll(app: FastAPI) -> None:
        try:
            await poll_job(app)
        finally:
            app.state.job_runs["poll"] = now_iso()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        version = await init_db(settings.db_path)
        logger.info("数据库就绪：%s（版本 %d）", settings.db_path, version)
        await app.state.auth.load()
        app.state.http_client = create_http_client(settings)
        scheduler: AsyncIOScheduler | None = None
        if settings.scheduler_enabled:
            scheduler = AsyncIOScheduler()
            scheduler.add_job(
                tracked_organize,
                "interval",
                seconds=settings.organize_interval_seconds,
                kwargs={"app": app},
                id="auto-organize",
                max_instances=1,  # 上一次还没跑完就不再启动新的
                coalesce=True,
                misfire_grace_time=None,  # 手机休眠/卡顿后醒来，错过的任务仍然补跑一次
            )
            scheduler.add_job(
                tracked_poll,
                "interval",
                minutes=settings.poll_interval_minutes,
                kwargs={"app": app},
                id="poll-subscriptions",
                max_instances=1,
                coalesce=True,
                misfire_grace_time=None,
                # 启动一分钟后先查一次，之后按间隔查
                next_run_time=datetime.now(timezone.utc) + timedelta(seconds=60),
            )
            scheduler.add_job(
                backup_job,
                "interval",
                hours=6,  # 每 6 小时看一眼，超过 20 小时没备份才真的备份
                kwargs={"app": app},
                id="backup-db",
                max_instances=1,
                coalesce=True,
                misfire_grace_time=None,
                next_run_time=datetime.now(timezone.utc) + timedelta(seconds=120),
            )
            scheduler.add_job(
                warmup_job,
                "interval",
                minutes=30,  # 把常看的番的资源先查好，打开详情页不用等（见 services/resource_warmup.py）
                kwargs={"app": app},
                id="warm-resources",
                max_instances=1,
                coalesce=True,
                misfire_grace_time=None,
                next_run_time=datetime.now(timezone.utc) + timedelta(seconds=180),
            )
            scheduler.start()
            logger.info(
                "后台任务已启动：每 %d 秒检查待整理的下载，每 %d 分钟检查追番订阅",
                settings.organize_interval_seconds,
                settings.poll_interval_minutes,
            )
        app.state.scheduler = scheduler
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.shutdown(wait=False)
            await app.state.http_client.aclose()

    app = FastAPI(title="AniPlay", version=__version__, lifespan=lifespan)
    app.state.auth = AuthManager(
        settings.db_path,
        env_passcode=settings.passcode,
        disabled=settings.auth_disabled,
    )

    # 先注册口令校验，再注册 CORS：后注册的在最外层，这样 401 响应也带跨域头，前端才能读到错误信息
    @app.middleware("http")
    async def require_passcode(request: Request, call_next):
        auth: AuthManager = request.app.state.auth
        path = request.url.path
        if (
            auth.disabled
            or request.method == "OPTIONS"
            or not (path == "/api" or path.startswith("/api/"))
            or path in _PUBLIC_API_PATHS
        ):
            return await call_next(request)
        if not auth.configured:
            return JSONResponse(
                status_code=401,
                content={"detail": "请先设置访问口令", "code": "setup_required"},
            )
        if request.method == "GET":
            stream_match = _STREAM_PATH_RE.match(path)
            if stream_match:
                play_token = request.query_params.get("play_token")
                if play_token and auth.verify_play_token(int(stream_match.group(1)), play_token):
                    return await call_next(request)
        if not auth.check_token(extract_bearer_token(request)):
            return JSONResponse(
                status_code=401,
                content={"detail": "需要登录：请输入访问口令", "code": "unauthorized"},
            )
        return await call_next(request)

    # 跨站保护：别的网站里的脚本不能借你的浏览器去操控 AniPlay（开放模式下尤其重要）
    allowed_origins = {"http://127.0.0.1:5173", "http://localhost:5173"} | {
        o.strip().rstrip("/") for o in settings.cors_origins.split(",") if o.strip()
    }

    extra_hosts = {h.strip().lower() for h in settings.allowed_hosts.split(",") if h.strip()}

    @app.middleware("http")
    async def request_guard(request: Request, call_next):
        path = request.url.path
        if (path == "/api" or path.startswith("/api/")) and not _host_allowed(
            request.headers.get("host", ""), extra_hosts
        ):
            return JSONResponse(
                status_code=403,
                content={
                    "detail": "不认识这个访问地址。请用 IP 地址访问，或把域名加进 ANIPLAY_ALLOWED_HOSTS",
                    "code": "bad_host",
                },
            )
        origin = request.headers.get("origin")
        try:
            origin_ok = bool(origin) and (
                origin.rstrip("/") in allowed_origins
                or urlsplit(origin).netloc == request.headers.get("host", "")
            )
        except ValueError:
            origin_ok = False  # 格式不对的 Origin 当作不可信
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and not origin_ok:
            # 浏览器会带上 Origin（跨站时必有）；没带 Origin 的是 curl、桌面端这类非浏览器，放行。
            # 带了但不在白名单里，或浏览器明说是跨站请求，都拒绝
            if origin or request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse(
                    status_code=403,
                    content={"detail": "不允许来自其他网站的请求", "code": "bad_origin"},
                )
        try:
            return await call_next(request)
        except Exception:  # noqa: BLE001
            # 兜底：任何没想到的错误都回一个统一的 JSON（并且带跨域头），界面才能显示原因而不是“连不上后端”
            logger.exception("处理请求出错：%s %s", request.method, request.url.path)
            return JSONResponse(
                status_code=500,
                content={"detail": "后端出错了，已记录到日志，请稍后再试", "code": "internal_error"},
            )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        problems = []
        for err in exc.errors():
            field = ".".join(str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path"))
            msg = str(err.get("msg", "")).removeprefix("Value error, ")
            problems.append(f"{field}：{msg}" if field else msg)
        return JSONResponse(
            status_code=422,
            content={
                "detail": "填写的内容有问题：" + "；".join(problems[:3]),
                "code": "validation_error",
                "errors": jsonable_encoder(exc.errors(), custom_encoder={Exception: str}),
            },
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(allowed_origins),
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # 压缩大于 1KB 的响应（前端 JS/CSS、日历、资源检索结果），在外网（Tailscale）访问时明显更快
    app.add_middleware(_GZipExceptMedia, minimum_size=1000)
    app.state.settings = settings
    # 同一时间只允许一个整理在运行（定时任务和手动点击不会同时搬文件）
    app.state.organize_lock = asyncio.Lock()
    # 同一时间只允许一个订阅检查在运行（定时任务和手动点击不会重复推送）
    app.state.poll_lock = asyncio.Lock()
    app.state.scheduler = None
    app.state.job_runs = {}  # 后台任务最近一次运行时间，给状态页看
    # 防止重复请求 Bangumi：同时只刷新一次，失败后短时间内不反复重试
    app.state.calendar_guard = RefreshGuard()
    app.include_router(health.router)
    app.include_router(auth_router.router)
    app.include_router(calendar.router)
    app.include_router(anime.router)
    app.include_router(resources.router)
    app.include_router(downloads.router)
    app.include_router(subscriptions.router)
    app.include_router(settings_router.router)
    app.include_router(jellyfin_router.router)
    app.include_router(events_router.router)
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
        app.mount("/assets", _ImmutableStaticFiles(directory=assets_dir), name="frontend-assets")

    index_file = resolved_root / "index.html"

    def index_response() -> FileResponse:
        # 入口页每次都向后端确认一下（没变化时只回 304），这样部署新版本后打开就是新的
        return FileResponse(index_file, headers={"Cache-Control": "no-cache"})

    @app.get("/", include_in_schema=False)
    async def serve_index() -> FileResponse:
        return index_response()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (resolved_root / full_path).resolve()
        if candidate.is_file() and candidate.is_relative_to(resolved_root):
            return FileResponse(candidate)
        return index_response()


class _GZipExceptMedia(GZipMiddleware):
    """压缩网页和接口响应，但不碰视频：视频本来就压缩过，再压只会拖慢手机，还会让播放器没法拖动进度条。"""

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and _STREAM_PATH_RE.match(scope["path"]):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


class _ImmutableStaticFiles(StaticFiles):
    """前端构建产物（assets/ 下）的文件名里带内容指纹，内容变了文件名就变，所以可以让浏览器长期缓存。"""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


_SAFE_HOST_SUFFIXES = (".local", ".lan", ".internal", ".home", ".localdomain", ".localhost", ".ts.net")


def _host_allowed(host_header: str, extra: set[str]) -> bool:
    """Host 头是否是自己人：IP、localhost、内网名、白名单。拒绝其他域名（防域名重绑定）。"""
    try:
        host = urlsplit("//" + host_header).hostname or ""
    except ValueError:
        return False  # 格式不对的 Host 头（如 "[::1"）
    host = host.lower().rstrip(".")
    if not host or host in extra or host == "localhost":
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    if "." not in host:
        return True  # 单个词的内网主机名，如 myphone、testserver
    return host.endswith(_SAFE_HOST_SUFFIXES)


def _setup_logging(settings: Settings) -> None:
    """日志同时输出到屏幕和数据目录下的 logs/aniplay.log（自动轮换，最多约 3MB），出问题时有据可查。"""
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        log_dir = settings.data_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(log_dir / "aniplay.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        )
    except OSError:
        pass  # 写不了日志文件就只输出到屏幕
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def run() -> None:
    # 在这里（而不是导入模块时）读取配置，测试导入本模块时不会受本机 .env 影响
    try:
        settings = get_settings()
    except ValidationError as exc:
        # 只说哪项配置不对，不回显填的值（可能是口令）
        print("AniPlay 的配置有问题，请检查 backend/.env 或环境变量：", file=sys.stderr)
        for err in exc.errors():
            name = ".".join(str(p) for p in err.get("loc", ())) or "配置"
            print(f"  - {name}：{str(err.get('msg', '')).removeprefix('Value error, ')}", file=sys.stderr)
        raise SystemExit(2) from None
    _setup_logging(settings)
    if settings.host not in ("127.0.0.1", "localhost", "::1"):
        logger.warning(
            "服务正在监听 %s，局域网内其他设备可以访问。接口受访问口令保护，"
            "但仍建议只在可信网络中使用。",
            settings.host,
        )
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    run()
