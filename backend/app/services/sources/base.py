"""资源站适配器基类与公共数据结构。"""

import base64
import binascii
import re
from abc import ABC, abstractmethod
from typing import Any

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
    hidden_other_works: int = 0  # 因为属于同系列的别的作品而没显示的条数


def normalize_info_hash(value: str | None) -> str | None:
    """把 40 位十六进制或 32 位 base32 的哈希统一成 40 位小写十六进制；格式不对返回 None。"""
    if not value:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9a-fA-F]{40}", value):
        return value.lower()
    if re.fullmatch(r"[A-Za-z2-7]{32}", value):
        try:
            return base64.b32decode(value.upper()).hex()
        except (binascii.Error, ValueError):
            return None
    return None


def extract_info_hash(magnet: str | None = None, torrent_url: str | None = None) -> str | None:
    """从磁力链接或 .torrent 地址中提取标准小写 info_hash（用于去重）。"""
    if magnet:
        match = _MAGNET_BTIH_RE.search(magnet)
        if match:
            return normalize_info_hash(match.group(1))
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
    if value < 1024:
        return None  # 有的 RSS 把大小填成 1 之类的占位值；真实视频不可能小于 1 KB，当作不知道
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


def parse_feed_or_raise(xml_text: str, site: str) -> Any:
    """解析 RSS。返回的不是 RSS（验证码页、代理登录页、被截断的内容）时报错，而不是当成“没有新资源”。"""
    import feedparser

    feed = feedparser.parse(xml_text)
    if not feed.entries and (feed.bozo or "<rss" not in xml_text[:2000].lower() and "<feed" not in xml_text[:2000].lower()):
        raise SourceError(f"{site} 返回的不是有效的 RSS（可能被网络拦截或站点异常）")
    return feed
