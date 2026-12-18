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
