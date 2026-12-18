"""系统配置与下载器测试接口。"""

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.database import connect
from app.services.downloaders import DownloaderError, QBittorrentDownloader
from app.services.settings_store import (
    AppSettingsPublic,
    AppSettingsUpdate,
    read_app_settings,
    to_public_settings,
    update_app_settings,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])


class TestQbRequest(BaseModel):
    qb_url: str | None = None
    qb_username: str | None = None
    qb_password: str | None = None


class TestQbResponse(BaseModel):
    ok: bool
    version: str | None = None
    message: str


@router.get("", response_model=AppSettingsPublic, summary="读取系统设置（密码脱敏）")
async def get_settings_api(request: Request) -> AppSettingsPublic:
    db = await connect(request.app.state.settings.db_path)
    try:
        internal = await read_app_settings(db)
        return to_public_settings(internal)
    finally:
        await db.close()


@router.put("", response_model=AppSettingsPublic, summary="保存系统设置")
async def put_settings_api(
    request: Request, body: AppSettingsUpdate
) -> AppSettingsPublic:
    db = await connect(request.app.state.settings.db_path)
    try:
        return await update_app_settings(db, body)
    finally:
        await db.close()


@router.post("/test-qb", response_model=TestQbResponse, summary="测试 qBittorrent 连接")
async def test_qb_api(
    request: Request, body: TestQbRequest | None = None
) -> TestQbResponse:
    db = await connect(request.app.state.settings.db_path)
    try:
        saved = await read_app_settings(db)
    finally:
        await db.close()

    qb_url = (body.qb_url.strip().rstrip("/") if body and body.qb_url else "") or saved.qb_url
    qb_username = (
        (body.qb_username.strip() if body and body.qb_username else "") or saved.qb_username
    )
    if body and body.qb_password:
        qb_password = body.qb_password
    elif qb_url == saved.qb_url and qb_username == saved.qb_username:
        qb_password = saved.qb_password
    else:
        # 地址或用户名换了：不能把已保存的密码发给一个新地址（否则任何人都能借此套出密码）
        qb_password = ""

    qb = QBittorrentDownloader(base_url=qb_url, username=qb_username, password=qb_password)
    try:
        version = await qb.test_connection()
        return TestQbResponse(
            ok=True,
            version=version,
            message=f"连接成功：qBittorrent {version}",
        )
    except DownloaderError as exc:
        return TestQbResponse(ok=False, version=None, message=str(exc))
