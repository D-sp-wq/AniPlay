"""资源站适配器基类与公共数据结构。"""

import re
from abc import ABC, abstractmethod

import httpx
from pydantic import BaseModel

from app.services.parser import ParsedTitle

_MAGNET_BTIH_RE = re.compile(r"btih:([A-Za-z0-9]{32,40})", re.IGNORECASE)
_URL_HASH_RE = re.compile(r"/([0-9a-fA-F]{40})\.torrent(?:$|\?)")


class SourceError(Exception):
    """请求或解析资源站失败。"""


class ResourceItem(BaseModel):
    source: str  # mikan / dmhy
    title: str
    magnet: str | None = None
    torrent_url: str | None = None
    info_hash: str | None = None
    size: str | None = None
    published_at: str | None = None
    page_url: str | None = None
    parsed: ParsedTitle


class ResourceSearchResponse(BaseModel):
    items: list[ResourceItem]
    warnings: list[str] = []
    subgroups: list[str] = []
    resolutions: list[str] = []


def extract_info_hash(magnet: str | None = None, torrent_url: str | None = None) -> str | None:
    """从磁力链接或 .torrent 地址中提取标准小写 info_hash（用于去重）。"""
    if magnet:
        match = _MAGNET_BTIH_RE.search(magnet)
        if match:
            return match.group(1).lower()
    if torrent_url:
        match = _URL_HASH_RE.search(torrent_url)
        if match:
            return match.group(1).lower()
    return None


def format_size(num_bytes: int | str | None) -> str | None:
    """把字节数格式化为人类可读大小（如 428.5 MB）。"""
    if num_bytes is None:
        return None
    try:
        value = int(num_bytes)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(value)
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return None


class BaseSource(ABC):
    """资源站适配器抽象基类。"""

    name: str

    @abstractmethod
    async def search(
        self, client: httpx.AsyncClient, keyword: str, limit: int = 30
    ) -> list[ResourceItem]:
        """按关键词检索资源条目。"""
