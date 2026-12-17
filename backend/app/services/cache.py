"""外部 API 响应的本地缓存，存在 SQLite 的 metadata_cache 表里。

时间一律用 UTC 存成 ISO 8601 文本，例如 2026-12-17T08:00:00+00:00。
过期的缓存不会被删除：外部 API 请求失败时，接口可以先拿旧数据顶上。
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import aiosqlite


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class CacheEntry:
    payload: str
    fetched_at: datetime
    expires_at: datetime

    def is_fresh(self, now: datetime | None = None) -> bool:
        return (now or utc_now()) < self.expires_at


async def read_cache(db: aiosqlite.Connection, key: str) -> CacheEntry | None:
    """读取缓存（不论是否过期）。没有记录或时间格式损坏时返回 None。"""
    async with db.execute(
        "SELECT payload, fetched_at, expires_at FROM metadata_cache WHERE cache_key = ?",
        (key,),
    ) as cursor:
        row = await cursor.fetchone()
    if row is None:
        return None
    try:
        fetched_at = _parse_time(row["fetched_at"])
        expires_at = _parse_time(row["expires_at"])
    except ValueError:
        return None
    return CacheEntry(payload=row["payload"], fetched_at=fetched_at, expires_at=expires_at)


async def write_cache(
    db: aiosqlite.Connection,
    key: str,
    payload: str,
    ttl: timedelta,
    now: datetime | None = None,
) -> CacheEntry:
    """写入（或覆盖）一条缓存，并立即提交。"""
    fetched_at = now or utc_now()
    entry = CacheEntry(payload=payload, fetched_at=fetched_at, expires_at=fetched_at + ttl)
    await db.execute(
        "INSERT INTO metadata_cache (cache_key, payload, fetched_at, expires_at) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(cache_key) DO UPDATE SET "
        "payload = excluded.payload, fetched_at = excluded.fetched_at, "
        "expires_at = excluded.expires_at",
        (key, payload, entry.fetched_at.isoformat(), entry.expires_at.isoformat()),
    )
    await db.commit()
    return entry


def _parse_time(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:  # 防御：没有时区的旧数据按 UTC 处理
        value = value.replace(tzinfo=UTC)
    return value
