"""qBittorrent WebUI 适配器。

注意：连接本机或局域网的 qBittorrent 时必须使用独立的、不走代理的 HTTP 客户端
（trust_env=False, proxy=None），避免受 ANIPLAY_PROXY 影响（见 PLAN.md 4.5 节）。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from app.services.downloaders.base import BaseDownloader, DownloaderError, TorrentRejected, TorrentStatus

ANIPLAY_CATEGORY = "aniplay"


class SubmissionUncertain(DownloaderError):
    """请求已发出，尚未确认下载器是否接收。"""


class QBittorrentDownloader(BaseDownloader):
    name = "qbittorrent"

    def __init__(
        self,
        base_url: str,
        username: str = "admin",
        password: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.username = username
        self.password = password
        self._transport = transport

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        # 显式禁用 proxy 与系统环境变量代理，确保直连 qBittorrent
        kwargs: dict[str, object] = {
            "base_url": self.base_url,
            "timeout": httpx.Timeout(15.0),
            "trust_env": False,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            kwargs["proxy"] = None

        async with httpx.AsyncClient(**kwargs) as client:  # type: ignore[arg-type]
            yield client

    async def _login(self, client: httpx.AsyncClient) -> None:
        if not self.password:
            # 没填密码：qBittorrent 若对本机免密码（设置里的“跳过本机客户端验证”），不用登录就能用
            try:
                probe = await client.get("/api/v2/app/version")
                if probe.status_code == 200:
                    return
            except httpx.HTTPError:
                pass  # 连不上的错误交给下面的登录请求去报
        try:
            resp = await client.post(
                "/api/v2/auth/login",
                data={"username": self.username, "password": self.password},
            )
        except httpx.TimeoutException as exc:
            raise DownloaderError(f"连接 qBittorrent 超时（{self.base_url}）") from exc
        except httpx.HTTPError as exc:
            raise DownloaderError(f"无法连接 qBittorrent（{self.base_url}）：{exc.__class__.__name__}") from exc

        # 不同版本的返回方式不同：旧版 200 + "Ok."（失败时 200 + "Fails."），
        # 新版成功返回 204（没有内容），失败返回 401，被封禁返回 403
        if resp.status_code in (401,):
            raise DownloaderError("qBittorrent 登录失败，请检查用户名或密码")
        if resp.status_code == 403:
            raise DownloaderError("qBittorrent 拒绝了登录（连续输错密码会被暂时封禁，请稍后再试）")
        if resp.status_code >= 400:
            raise DownloaderError(f"qBittorrent 登录出错（HTTP {resp.status_code}）")
        if resp.status_code != 204 and resp.text.strip() != "Ok.":
            raise DownloaderError("qBittorrent 登录失败，请检查用户名或密码")

    async def test_connection(self) -> str:
        async with self._client() as client:
            await self._login(client)
            try:
                resp = await client.get("/api/v2/app/version")
                resp.raise_for_status()
                return resp.text.strip()
            except httpx.HTTPError as exc:
                raise DownloaderError(f"获取 qBittorrent 版本失败：{exc.__class__.__name__}") from exc

    async def add_torrent(
        self,
        magnet_or_torrent: str,
        save_path: str = "",
        upload_limit_kbps: int = 0,
        torrent_file: bytes | None = None,
    ) -> None:
        """推送下载。给了 torrent_file（种子文件内容）就直接上传，qBittorrent 不用自己去下载种子链接
        （手机上的 qBittorrent 不走代理，连不上 Mikan 这类站点）。"""
        data: dict[str, str] = {
            "category": ANIPLAY_CATEGORY,
            # 下载完成即停止做种（PLAN.md 4.5 节）
            "ratioLimit": "0",
            "seedingTimeLimit": "0",
        }
        if torrent_file is None:
            data["urls"] = magnet_or_torrent
        if save_path.strip():
            data["savepath"] = save_path.strip()
        if upload_limit_kbps > 0:
            data["upLimit"] = str(upload_limit_kbps * 1024)

        async with self._client() as client:
            await self._login(client)
            try:
                files = (
                    {"torrents": ("aniplay.torrent", torrent_file, "application/x-bittorrent")}
                    if torrent_file is not None
                    else None
                )
                resp = await client.post("/api/v2/torrents/add", data=data, files=files)
                resp.raise_for_status()
            except (httpx.ReadError, httpx.ReadTimeout, httpx.WriteTimeout, httpx.WriteError,
                    httpx.RemoteProtocolError) as exc:
                raise SubmissionUncertain("下载器未确认接收，已保留任务等待核对") from exc
            except httpx.HTTPError as exc:
                raise DownloaderError(f"推送种子到 qBittorrent 失败：{exc.__class__.__name__}") from exc

            if resp.text.strip() == "Fails.":
                raise TorrentRejected("qBittorrent 拒绝了该种子或磁力链接（链接失效，或已经在 qBittorrent 里）")

    async def list_torrents(self, category: str = ANIPLAY_CATEGORY) -> list[TorrentStatus]:
        async with self._client() as client:
            await self._login(client)
            try:
                resp = await client.get("/api/v2/torrents/info", params={"category": category})
                resp.raise_for_status()
                raw_list = resp.json()
            except httpx.HTTPError as exc:
                raise DownloaderError(f"查询 qBittorrent 任务失败：{exc.__class__.__name__}") from exc
            except ValueError as exc:
                raise DownloaderError("qBittorrent 返回的任务数据格式不正确") from exc

        torrents: list[TorrentStatus] = []
        if not isinstance(raw_list, list):
            raise DownloaderError("qBittorrent 返回的任务列表格式不正确")
        for item in raw_list:
            if not isinstance(item, dict) or not item.get("hash"):
                raise DownloaderError("qBittorrent 返回的任务信息不完整")
            torrents.append(
                TorrentStatus(
                    gid=str(item.get("hash") or "").lower(),
                    name=str(item.get("name") or ""),
                    state=str(item.get("state") or "unknown"),
                    progress=float(item.get("progress") or 0.0),
                    size_bytes=int(item.get("size") or 0),
                    dlspeed=int(item.get("dlspeed") or 0),
                    upspeed=int(item.get("upspeed") or 0),
                    save_path=str(item.get("save_path") or ""),
                    content_path=str(item.get("content_path") or ""),
                    added_on=int(item.get("added_on") or 0),
                    category=str(item.get("category") or ""),
                )
            )
        return torrents

    async def list_files(self, gid: str) -> list[str]:
        """这个种子确切包含的文件（相对保存目录的路径）。"""
        async with self._client() as client:
            await self._login(client)
            try:
                resp = await client.get("/api/v2/torrents/files", params={"hash": gid})
                resp.raise_for_status()
                files = resp.json()
                if not isinstance(files, list) or any(not isinstance(item, dict) for item in files):
                    raise DownloaderError("下载器返回的文件清单格式错误")
                selected = [item for item in files if item.get("priority", 1) != 0]
                if any(not isinstance(item.get("name"), str) or not item["name"] for item in selected):
                    raise DownloaderError("下载器返回的文件清单不完整")
                if any(float(item.get("progress", 1)) < 1 for item in selected):
                    raise DownloaderError("所选文件尚未全部完成")
                return [item["name"] for item in selected]
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                raise DownloaderError(f"查询种子文件列表失败：{exc.__class__.__name__}") from exc

    async def _post_with_fallback(
        self, primary: str, fallback: str, data: dict[str, str], action_name: str
    ) -> None:
        async with self._client() as client:
            await self._login(client)
            try:
                resp = await client.post(primary, data=data)
                if resp.status_code == 404:
                    resp = await client.post(fallback, data=data)
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                raise DownloaderError(f"qBittorrent {action_name}失败：{exc.__class__.__name__}") from exc

    async def pause(self, hashes: str) -> None:
        # qBittorrent v5 使用 /stop，v4 使用 /pause
        await self._post_with_fallback(
            "/api/v2/torrents/stop",
            "/api/v2/torrents/pause",
            {"hashes": hashes},
            "暂停",
        )

    async def resume(self, hashes: str) -> None:
        # qBittorrent v5 使用 /start，v4 使用 /resume
        await self._post_with_fallback(
            "/api/v2/torrents/start",
            "/api/v2/torrents/resume",
            {"hashes": hashes},
            "恢复",
        )

    async def delete(self, hashes: str, delete_files: bool = False) -> None:
        async with self._client() as client:
            await self._login(client)
            try:
                resp = await client.post(
                    "/api/v2/torrents/delete",
                    data={"hashes": hashes, "deleteFiles": "true" if delete_files else "false"},
                )
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                raise DownloaderError(f"qBittorrent 删除失败：{exc.__class__.__name__}") from exc
