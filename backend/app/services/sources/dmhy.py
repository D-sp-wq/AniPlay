"""DMHY（动漫花园）RSS 资源搜索适配器。"""

import feedparser
import httpx

from app.services.parser import parse_title
from app.services.sources.base import BaseSource, ResourceItem, SourceError, extract_info_hash, format_size

DMHY_SEARCH_RSS = "https://share.dmhy.org/topics/rss/rss.xml"


class DmhySource(BaseSource):
    name = "dmhy"

    async def search(
        self, client: httpx.AsyncClient, keyword: str, limit: int = 30
    ) -> list[ResourceItem]:
        try:
            response = await client.get(DMHY_SEARCH_RSS, params={"keyword": keyword})
            response.raise_for_status()
            xml_text = response.text
        except httpx.TimeoutException as exc:
            raise SourceError("DMHY 连接超时，请检查代理设置") from exc
        except httpx.HTTPError as exc:
            raise SourceError(f"DMHY 请求失败：{exc.__class__.__name__}") from exc

        return self.parse_rss(xml_text, limit=limit)

    @classmethod
    def parse_rss(cls, xml_text: str, limit: int = 30) -> list[ResourceItem]:
        feed = feedparser.parse(xml_text)
        items: list[ResourceItem] = []

        for entry in feed.entries[:limit]:
            title = str(entry.get("title") or "").strip()
            if not title:
                continue

            magnet: str | None = None
            torrent_url: str | None = None
            size_bytes: str | int | None = None

            for enc in entry.get("enclosures") or []:
                href = str(enc.get("href") or "").strip()
                if not href:
                    continue
                if href.startswith("magnet:"):
                    magnet = href
                elif not torrent_url:
                    torrent_url = href
                if not size_bytes and enc.get("length"):
                    size_bytes = enc.get("length")

            if not magnet and not torrent_url:
                continue

            info_hash = extract_info_hash(magnet=magnet, torrent_url=torrent_url)
            items.append(
                ResourceItem(
                    source=cls.name,
                    title=title,
                    magnet=magnet,
                    torrent_url=torrent_url,
                    info_hash=info_hash,
                    size=format_size(size_bytes),
                    published_at=str(entry.get("published") or "").strip() or None,
                    page_url=str(entry.get("link") or "").strip() or None,
                    parsed=parse_title(title),
                )
            )
        return items
