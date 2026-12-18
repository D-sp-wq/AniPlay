"""多资源站并发聚合检索。"""

import asyncio

import httpx

from app.services.sources.base import BaseSource, ResourceItem, ResourceSearchResponse, SourceError
from app.services.sources.dmhy import DmhySource
from app.services.sources.mikan import MikanSource

SOURCES: dict[str, BaseSource] = {
    "mikan": MikanSource(),
    "dmhy": DmhySource(),
}


def _dedupe(items: list[ResourceItem]) -> list[ResourceItem]:
    """Mikan 和 DMHY 经常收录同一个种子：按 info_hash 只留第一条，
    并用重复的那条补上第一条缺的磁力链接、种子地址或大小。"""
    kept: dict[str, ResourceItem] = {}
    result: list[ResourceItem] = []
    for item in items:
        if not item.info_hash:
            result.append(item)
            continue
        first = kept.get(item.info_hash)
        if first is None:
            kept[item.info_hash] = item
            result.append(item)
            continue
        for field in ("magnet", "torrent_url", "size"):
            if not getattr(first, field) and getattr(item, field):
                setattr(first, field, getattr(item, field))
    return result


async def search_resources(
    client: httpx.AsyncClient,
    keyword: str,
    source: str = "all",
    limit: int = 40,
) -> ResourceSearchResponse:
    """并发查询选定资源站；单个站点失败时返回警告而不影响其他站点结果。"""
    if source == "all":
        selected = list(SOURCES.values())
    elif source in SOURCES:
        selected = [SOURCES[source]]
    else:
        raise ValueError(f"不支持的资源站：{source}")

    per_source_limit = max(10, limit // len(selected))
    tasks = [src.search(client, keyword, limit=per_source_limit) for src in selected]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    items: list[ResourceItem] = []
    warnings: list[str] = []
    for src, result in zip(selected, results, strict=True):
        if isinstance(result, SourceError):
            warnings.append(str(result))
        elif isinstance(result, Exception):
            warnings.append(f"{src.name} 检索异常：{result}")
        else:
            items.extend(result)

    items = _dedupe(items)

    # 汇总可选字幕组与分辨率，方便前端直接渲染筛选标签
    subgroups = sorted({item.parsed.subgroup for item in items if item.parsed.subgroup})
    resolutions = sorted(
        {item.parsed.resolution for item in items if item.parsed.resolution},
        key=lambda r: {"2160p": 0, "1080p": 1, "720p": 2}.get(r, 9),
    )

    return ResourceSearchResponse(
        items=items[:limit],
        warnings=warnings,
        subgroups=subgroups,
        resolutions=resolutions,
    )
