"""Jellyfin 联动：整理完成后通知 Jellyfin 扫描媒体库，并检查 / 创建 Anime 媒体库。

为什么用 API 刷新而不是依赖 Jellyfin 的“实时监控”：手机上是 proot 环境，文件变动通知
（inotify）不一定可靠；整理完成后主动调一次刷新，结果是确定的。

和 qBittorrent 一样，连接本机的 Jellyfin 必须用独立的、不走代理的 HTTP 客户端，
避免被 ANIPLAY_PROXY 影响。所有请求都有超时，失败只记日志，不影响整理本身。
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import httpx

logger = logging.getLogger("aniplay.jellyfin")


class JellyfinError(Exception):
    """连接或操作 Jellyfin 失败（message 为中文说明）。"""


@dataclass
class Library:
    name: str
    paths: list[str] = field(default_factory=list)
    collection_type: str | None = None


def _norm(path: str) -> PurePosixPath:
    return PurePosixPath(path.replace("\\", "/").rstrip("/") or "/")


def path_covers(library_path: str, target: str) -> bool:
    """媒体库目录是否等于或包含 target。"""
    lib, tgt = _norm(library_path), _norm(target)
    return lib == tgt or lib in tgt.parents


def path_inside(library_path: str, folder: str) -> bool:
    """媒体库目录是否在 folder 里面（或就是它）。"""
    lib, fld = _norm(library_path), _norm(folder)
    return lib == fld or fld in lib.parents


class JellyfinClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.api_key = api_key.strip()
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        kwargs: dict[str, object] = {
            "base_url": self.base_url,
            "timeout": httpx.Timeout(15.0),
            "trust_env": False,
            "headers": {"Authorization": f'MediaBrowser Token="{self.api_key}"'},
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            kwargs["proxy"] = None
        async with httpx.AsyncClient(**kwargs) as client:  # type: ignore[arg-type]
            yield client

    async def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        if not self.configured:
            raise JellyfinError("还没有设置 Jellyfin 地址和 API 密钥")
        try:
            async with self._client() as client:
                resp = await client.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            raise JellyfinError(f"连接 Jellyfin 超时（{self.base_url}）") from exc
        except httpx.HTTPError as exc:
            raise JellyfinError(f"无法连接 Jellyfin（{self.base_url}）：{exc.__class__.__name__}") from exc
        if resp.status_code == 401:
            raise JellyfinError("Jellyfin 拒绝了 API 密钥，请检查密钥是否正确（在 Jellyfin 控制台 → API 密钥 里创建）")
        if resp.status_code == 403:
            raise JellyfinError("这个 API 密钥没有足够的权限")
        if resp.status_code >= 400:
            raise JellyfinError(f"Jellyfin 返回错误（HTTP {resp.status_code}）")
        return resp

    async def test_connection(self) -> str:
        """返回 “服务器名 版本”。"""
        resp = await self._request("GET", "/System/Info")
        try:
            data = resp.json()
        except ValueError as exc:
            raise JellyfinError("Jellyfin 返回的数据格式不正确") from exc
        return f"{data.get('ServerName', 'Jellyfin')} {data.get('Version', '')}".strip()

    async def list_libraries(self) -> list[Library]:
        resp = await self._request("GET", "/Library/VirtualFolders")
        try:
            raw = resp.json()
        except ValueError as exc:
            raise JellyfinError("Jellyfin 返回的数据格式不正确") from exc
        libraries: list[Library] = []
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict):
                continue
            libraries.append(
                Library(
                    name=str(item.get("Name", "")),
                    paths=[str(p) for p in item.get("Locations") or []],
                    collection_type=item.get("CollectionType"),
                )
            )
        return libraries

    async def create_library(self, name: str, path: str, collection_type: str = "tvshows") -> None:
        await self._request(
            "POST",
            "/Library/VirtualFolders",
            params={"name": name, "collectionType": collection_type, "refreshLibrary": "true"},
            json={"LibraryOptions": {"PathInfos": [{"Path": path}]}},
        )

    async def remove_library(self, name: str) -> None:
        """只移除媒体库设置，不会删除磁盘上的任何文件。"""
        await self._request("DELETE", "/Library/VirtualFolders", params={"name": name})

    async def refresh(self) -> None:
        """让 Jellyfin 立刻开始扫描所有媒体库（后台进行，这里不等它扫完）。"""
        await self._request("POST", "/Library/Refresh")


async def notify_library_changed(client: JellyfinClient) -> str | None:
    """整理完成后调用：尽力而为，失败只返回错误说明，不抛异常。未设置 Jellyfin 时什么也不做。"""
    if not client.configured:
        return None
    try:
        await client.refresh()
    except JellyfinError as exc:
        logger.warning("通知 Jellyfin 刷新失败：%s", exc)
        return str(exc)
    except Exception:  # 联动只是锦上添花，任何意外都不能影响整理
        logger.exception("通知 Jellyfin 刷新时出现意外错误")
        return "通知 Jellyfin 刷新时出现意外错误"
    logger.info("已通知 Jellyfin 刷新媒体库")
    return None
