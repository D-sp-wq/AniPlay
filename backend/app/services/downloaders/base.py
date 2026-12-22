"""下载器抽象基类与统一状态模型。"""

from abc import ABC, abstractmethod

from pydantic import BaseModel


class DownloaderError(Exception):
    """下载器连接或操作失败（message 为中文说明）。"""


class TorrentRejected(DownloaderError):
    """下载器是连得上的，但拒绝了这一个种子（链接失效、已经在下载器里等）。

    和“下载器连不上”要区分开：前者只影响这一个资源，后者说明后面的也不用试了。
    """


class TorrentStatus(BaseModel):
    gid: str  # qBittorrent 中为 info_hash
    name: str
    state: str
    progress: float  # 0.0 ~ 1.0
    size_bytes: int = 0
    dlspeed: int = 0
    upspeed: int = 0
    save_path: str = ""
    content_path: str = ""  # 下载内容的位置：单文件为文件路径，多文件为目录
    category: str = ""
    added_on: int = 0


class BaseDownloader(ABC):
    """下载器统一接口。"""

    name: str

    @abstractmethod
    async def test_connection(self) -> str:
        """测试连接并返回下载器版本字符串。"""

    @abstractmethod
    async def add_torrent(
        self,
        magnet_or_torrent: str,
        save_path: str = "",
        upload_limit_kbps: int = 0,
    ) -> None:
        """添加下载任务。"""

    @abstractmethod
    async def list_torrents(self, category: str = "aniplay") -> list[TorrentStatus]:
        """查询当前下载列表。"""

    @abstractmethod
    async def pause(self, hashes: str) -> None:
        """暂停任务。"""

    @abstractmethod
    async def resume(self, hashes: str) -> None:
        """恢复任务。"""

    @abstractmethod
    async def delete(self, hashes: str, delete_files: bool = False) -> None:
        """删除任务（默认保留已下载文件）。"""
