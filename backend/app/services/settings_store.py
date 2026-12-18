"""系统配置读写服务（存放在 SQLite settings 表）。

密码等敏感字段不会在对外返回模型中明文暴露，只返回是否已设置（qb_password_set）。
"""

from pathlib import PurePosixPath, PureWindowsPath

import aiosqlite
from pydantic import BaseModel, Field, field_validator

from app.services.organizer import DEFAULT_NAME_TEMPLATE, validate_name_template

DEFAULTS: dict[str, str] = {
    "qb_url": "http://127.0.0.1:8081",
    "qb_username": "admin",
    "qb_password": "",
    "download_dir": "/media/Downloads",
    "media_dir": "/media/Anime",
    "upload_limit_kbps": "0",
    "auto_organize": "true",
    "rename_template": DEFAULT_NAME_TEMPLATE,
    "jellyfin_url": "http://127.0.0.1:8096",
    "jellyfin_api_key": "",
}


class AppSettingsInternal(BaseModel):
    qb_url: str = "http://127.0.0.1:8081"
    qb_username: str = "admin"
    qb_password: str = ""
    download_dir: str = "/media/Downloads"
    media_dir: str = "/media/Anime"
    upload_limit_kbps: int = 0
    auto_organize: bool = True  # 下载完成后自动整理到媒体库
    rename_template: str = DEFAULT_NAME_TEMPLATE
    jellyfin_url: str = "http://127.0.0.1:8096"
    jellyfin_api_key: str = ""  # 留空表示不联动 Jellyfin


class AppSettingsPublic(BaseModel):
    qb_url: str
    qb_username: str
    qb_password_set: bool
    download_dir: str
    media_dir: str
    upload_limit_kbps: int
    auto_organize: bool
    rename_template: str
    jellyfin_url: str
    jellyfin_api_key_set: bool


class AppSettingsUpdate(BaseModel):
    qb_url: str | None = None
    qb_username: str | None = None
    qb_password: str | None = None
    clear_qb_password: bool = False
    download_dir: str | None = None
    media_dir: str | None = None
    upload_limit_kbps: int | None = Field(default=None, ge=0, le=1_000_000)
    auto_organize: bool | None = None
    rename_template: str | None = None
    jellyfin_url: str | None = None
    jellyfin_api_key: str | None = None
    clear_jellyfin_api_key: bool = False

    @field_validator("download_dir", "media_dir")
    @classmethod
    def _check_dir(cls, value: str | None) -> str | None:
        if value is None or value.strip() == "":
            return None
        return validate_dir_setting(value)

    @field_validator("rename_template")
    @classmethod
    def _check_template(cls, value: str | None) -> str | None:
        if value is None or value.strip() == "":
            return None  # 留空表示不修改
        return validate_name_template(value)


def validate_dir_setting(value: str) -> str:
    """目录设置必须是绝对路径，且不能是根目录或含 ..（避免文件被整理到意想不到的地方）。"""
    cleaned = value.strip()
    posix = PurePosixPath(cleaned)
    windows = PureWindowsPath(cleaned)
    if not (posix.is_absolute() or windows.is_absolute()):
        raise ValueError("目录必须是完整路径（以 / 开头，Windows 如 D:\\Media）")
    if ".." in posix.parts or ".." in windows.parts:
        raise ValueError("目录里不能包含 ..")
    if cleaned in ("/", "\\") or (windows.drive and windows.parts == (windows.drive + "\\",)):
        raise ValueError("不能把根目录当作下载或媒体库目录")
    return cleaned


def _stored_template(value: str) -> str:
    try:
        return validate_name_template(value)
    except ValueError:
        return DEFAULT_NAME_TEMPLATE


async def read_app_settings(db: aiosqlite.Connection) -> AppSettingsInternal:
    """读取完整系统配置（含密码，仅限后端内部调用下载器使用）。"""
    values = dict(DEFAULTS)
    async with db.execute("SELECT key, value FROM settings") as cursor:
        rows = await cursor.fetchall()
    for row in rows:
        key = str(row["key"])
        if key in values:
            values[key] = str(row["value"])

    try:
        upload_limit = max(0, int(values["upload_limit_kbps"] or 0))
    except ValueError:
        upload_limit = 0

    return AppSettingsInternal(
        qb_url=values["qb_url"].strip().rstrip("/") or DEFAULTS["qb_url"],
        qb_username=values["qb_username"].strip() or DEFAULTS["qb_username"],
        qb_password=values["qb_password"],
        download_dir=values["download_dir"].strip() or DEFAULTS["download_dir"],
        media_dir=values["media_dir"].strip() or DEFAULTS["media_dir"],
        upload_limit_kbps=upload_limit,
        auto_organize=values["auto_organize"].strip().lower() not in ("false", "0", "no", "off"),
        rename_template=_stored_template(values["rename_template"]),
        jellyfin_url=values["jellyfin_url"].strip().rstrip("/") or DEFAULTS["jellyfin_url"],
        jellyfin_api_key=values["jellyfin_api_key"].strip(),
    )


def to_public_settings(internal: AppSettingsInternal) -> AppSettingsPublic:
    return AppSettingsPublic(
        qb_url=internal.qb_url,
        qb_username=internal.qb_username,
        qb_password_set=bool(internal.qb_password),
        download_dir=internal.download_dir,
        media_dir=internal.media_dir,
        upload_limit_kbps=internal.upload_limit_kbps,
        auto_organize=internal.auto_organize,
        rename_template=internal.rename_template,
        jellyfin_url=internal.jellyfin_url,
        jellyfin_api_key_set=bool(internal.jellyfin_api_key),
    )


async def update_app_settings(
    db: aiosqlite.Connection, payload: AppSettingsUpdate
) -> AppSettingsPublic:
    """更新系统配置并持久化到 SQLite settings 表。"""
    current = await read_app_settings(db)
    updates: dict[str, str] = {}

    if payload.qb_url is not None:
        cleaned = payload.qb_url.strip().rstrip("/")
        if cleaned:
            updates["qb_url"] = cleaned
    if payload.qb_username is not None:
        cleaned = payload.qb_username.strip()
        if cleaned:
            updates["qb_username"] = cleaned
    if payload.clear_qb_password:
        updates["qb_password"] = ""
    elif payload.qb_password is not None and payload.qb_password != "":
        updates["qb_password"] = payload.qb_password
    elif (
        updates.get("qb_url", current.qb_url) != current.qb_url
        or updates.get("qb_username", current.qb_username) != current.qb_username
    ):
        # 换了地址或用户名却没给新密码：不能让旧密码跟着发到新地址去
        updates["qb_password"] = ""
    if payload.download_dir is not None:
        cleaned = payload.download_dir.strip()
        if cleaned:
            updates["download_dir"] = cleaned
    if payload.media_dir is not None:
        cleaned = payload.media_dir.strip()
        if cleaned:
            updates["media_dir"] = cleaned
    if payload.upload_limit_kbps is not None:
        updates["upload_limit_kbps"] = str(payload.upload_limit_kbps)
    if payload.auto_organize is not None:
        updates["auto_organize"] = "true" if payload.auto_organize else "false"
    if payload.rename_template is not None:
        updates["rename_template"] = payload.rename_template

    if payload.jellyfin_url is not None:
        cleaned = payload.jellyfin_url.strip().rstrip("/")
        if cleaned:
            updates["jellyfin_url"] = cleaned
    if payload.clear_jellyfin_api_key:
        updates["jellyfin_api_key"] = ""
    elif payload.jellyfin_api_key is not None and payload.jellyfin_api_key.strip() != "":
        updates["jellyfin_api_key"] = payload.jellyfin_api_key.strip()
    elif updates.get("jellyfin_url", current.jellyfin_url) != current.jellyfin_url:
        updates["jellyfin_api_key"] = ""  # 换了 Jellyfin 地址：旧密钥不能发给新地址

    for key, value in updates.items():
        await db.execute(
            """
            INSERT INTO settings (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = CURRENT_TIMESTAMP
            """,
            (key, value),
        )
    if updates:
        await db.commit()

    refreshed = await read_app_settings(db)
    if not updates:
        return to_public_settings(current)
    return to_public_settings(refreshed)
