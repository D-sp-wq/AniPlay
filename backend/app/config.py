"""读取配置。

配置来源优先级（高 → 低）：系统环境变量 > 数据目录里的 `.env` > `backend/.env` > 下面写的默认值。
所有配置项的环境变量名都以 `ANIPLAY_` 开头，例如 `ANIPLAY_PROXY`。
"""

import os
from functools import lru_cache
from pathlib import Path
import sys

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import __version__

# backend/ 目录与项目根目录，用 pathlib 计算，Mac / Windows 通用
BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
if getattr(sys, "frozen", False):
    DEFAULT_DATA_DIR = Path.home() / ".aniplay" / "data"
else:
    DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
ENV_FILE = BACKEND_DIR / ".env"
# 数据目录里的 .env：重新部署（覆盖代码目录）不会丢，手机上的监听地址等设置放这里最稳妥。
# 数据目录位置本身只能来自环境变量 ANIPLAY_DATA_DIR（homedroid 会注入），否则用默认位置。
_DATA_DIR_ENV_FILE = Path(os.environ.get("ANIPLAY_DATA_DIR") or DEFAULT_DATA_DIR).expanduser() / ".env"

_PROXY_SCHEMES = ("http://", "https://", "socks5://", "socks5h://")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ENV_FILE, _DATA_DIR_ENV_FILE),  # 后面的优先
        env_file_encoding="utf-8-sig",  # 兼容 Windows 记事本保存时带的 BOM
        env_prefix="ANIPLAY_",
        extra="ignore",
        populate_by_name=True,  # 代码里（如测试）仍可用 Settings(port=...) 传值
    )

    # 监听地址：默认只允许本机访问。开放局域网需显式改成 0.0.0.0（见 PLAN.md 4.5 节）
    # homedroid 部署时注入的 HOST=0.0.0.0 故意不读取，监听地址只认 ANIPLAY_HOST
    host: str = "127.0.0.1"
    # 端口：优先读 ANIPLAY_PORT；没有时读 PORT（homedroid 部署会自动分配并注入 PORT）
    port: int = Field(8000, ge=1, le=65535, validation_alias=AliasChoices("ANIPLAY_PORT", "PORT"))

    # 数据目录：存放 SQLite 数据库等运行数据。相对路径按项目根目录解析，留空使用默认值
    data_dir: Path = DEFAULT_DATA_DIR

    # 外部请求使用的代理，例如 http://127.0.0.1:7890。
    # 留空表示不使用代理（也不会读取系统代理设置，避免出现“不知道走没走代理”的情况）
    proxy: str | None = None

    # 外部请求超时时间（秒），必须大于 0
    http_timeout: float = Field(15.0, gt=0)

    # 访问 Bangumi 等外部 API 时的 User-Agent（Bangumi API 要求必须带）
    user_agent: str = f"AniPlay/{__version__}"

    # 可选：显式指定前端构建产物目录（需包含 index.html）。留空时按默认路径查找
    frontend_dir: Path | None = None

    # 访问口令：留空表示第一次打开页面时由你自己设置（存在数据库里，只存哈希）。
    # 填写后以这里为准（适合 Docker），页面里不能再修改。
    passcode: str | None = None

    # 仅用于开发和自动测试：设为 true 会关闭口令校验。正常使用请保持 false
    auth_disabled: bool = False

    # 额外允许跨站访问 API 的网页地址，逗号分隔，例如 http://192.168.0.2:5173。
    # 默认只有页面和接口同源（手机自带的网页、桌面端）以及本机开发服务器能用。
    cors_origins: str = ""

    # 额外允许的访问域名（逗号分隔），例如 Tailscale 的 MagicDNS 名 phone.tailnet.ts.net。
    # IP 地址、localhost、没有点的内网名（如 myphone）、.local / .lan / .ts.net 结尾的名字默认可用；
    # 其他域名的请求一律拒绝，防止恶意网站通过“域名重绑定”冒充同源来操控 AniPlay。
    allowed_hosts: str = ""

    # 后台定时任务（目前用于下载完成后自动整理）。测试或调试时可关闭
    scheduler_enabled: bool = True
    # 每隔多少秒检查一次有没有下载完成、等待整理的任务（手机上不宜太频繁）
    organize_interval_seconds: int = Field(30, ge=5, le=3600)
    # 每隔多少分钟检查一次追番订阅有没有新的一集（手机上不宜太频繁，资源站也不喜欢频繁请求）
    poll_interval_minutes: int = Field(30, ge=1, le=1440)

    @field_validator("passcode", mode="before")
    @classmethod
    def _normalize_passcode(cls, value: object) -> object:
        if isinstance(value, str):
            # 只去掉首尾换行，保留口令里可能有意的空格
            value = value.strip("\r\n")
            if not value:
                return None
            if len(value) < 6:
                raise ValueError("ANIPLAY_PASSCODE 至少需要 6 个字符")
        return value

    @field_validator("data_dir", mode="before")
    @classmethod
    def _empty_data_dir_to_default(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return DEFAULT_DATA_DIR
        return value

    @field_validator("data_dir")
    @classmethod
    def _resolve_data_dir(cls, value: Path) -> Path:
        if any(ord(ch) < 32 for ch in str(value)):
            raise ValueError(
                "路径中含有控制字符。Windows 路径请用正斜杠（如 D:/AniPlay/data），"
                "或不加引号的反斜杠"
            )
        value = value.expanduser()
        if not value.is_absolute():
            value = PROJECT_ROOT / value
        return value.resolve()

    @field_validator("proxy", mode="before")
    @classmethod
    def _normalize_proxy(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None
            if not value.lower().startswith(_PROXY_SCHEMES):
                raise ValueError(
                    "ANIPLAY_PROXY 需要带协议前缀，例如 http://127.0.0.1:7890 "
                    "或 socks5://127.0.0.1:7890"
                )
        return value

    @field_validator("frontend_dir", mode="before")
    @classmethod
    def _empty_frontend_dir_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("frontend_dir")
    @classmethod
    def _resolve_frontend_dir(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        if any(ord(ch) < 32 for ch in str(value)):
            raise ValueError("前端目录路径中含有控制字符")
        value = value.expanduser()
        if not value.is_absolute():
            value = PROJECT_ROOT / value
        return value.resolve()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "aniplay.db"

    def resolve_frontend_dir(self) -> Path | None:
        """按优先级查找可用的前端构建目录：显式配置 > 仓库 frontend/dist > data_dir/frontend。"""
        candidates: list[Path] = []
        if self.frontend_dir is not None:
            candidates.append(self.frontend_dir)
        candidates.append(PROJECT_ROOT / "frontend" / "dist")
        candidates.append(self.data_dir / "frontend")

        for candidate in candidates:
            if (candidate / "index.html").is_file():
                return candidate
        return None


@lru_cache
def get_settings() -> Settings:
    """返回全局唯一的配置对象（第一次调用时读取，之后复用）。"""
    try:
        return Settings()
    except UnicodeDecodeError as exc:
        raise RuntimeError(
            f"{ENV_FILE} 不是 UTF-8 编码，无法读取。请用记事本或 VS Code 另存为 UTF-8；"
            "不要在 PowerShell 里用 > 或 >> 写入 .env（会生成 UTF-16 文件）。"
        ) from exc
