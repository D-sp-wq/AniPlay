"""追番订阅管理接口。"""

import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, Field

from app.timeutil import iso_utc
from app.database import connect
from app.services.subscription_service import (
    SubscriptionNotFound,
    poll_all_subscriptions,
    poll_subscription,
)

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions"])


class SubscriptionCreate(BaseModel):
    bangumi_id: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=200)
    poster_url: str | None = None
    source: Literal["all", "mikan", "dmhy"] = "all"
    rss_url: str = ""
    search_keyword: str = Field("", max_length=200)
    subgroup_filter: str = ""
    resolution_filter: str = ""
    include_keywords: str = ""
    exclude_keywords: str = ""
    save_dir: str = ""
    season: int = Field(1, ge=1, le=99)
    episode_offset: int = Field(0, ge=0, le=999)
    max_episode: int = Field(0, ge=0, le=999)
    enabled: bool = True


class SubscriptionUpdate(BaseModel):
    source: Literal["all", "mikan", "dmhy"] | None = None
    search_keyword: str | None = Field(default=None, max_length=200)
    subgroup_filter: str | None = None
    resolution_filter: str | None = None
    include_keywords: str | None = None
    exclude_keywords: str | None = None
    save_dir: str | None = None
    season: int | None = Field(default=None, ge=1, le=99)
    episode_offset: int | None = Field(default=None, ge=0, le=999)
    max_episode: int | None = Field(default=None, ge=0, le=999)
    enabled: bool | None = None


class SubscriptionItem(BaseModel):
    id: int
    bangumi_id: int
    title: str
    poster_url: str | None
    source: str
    rss_url: str
    subgroup_filter: str
    resolution_filter: str
    include_keywords: str
    exclude_keywords: str
    save_dir: str
    season: int
    episode_offset: int = 0
    max_episode: int = 0
    enabled: bool
    search_keyword: str = ""
    last_checked_at: str | None
    last_check_status: str | None = None  # ok / error
    last_check_message: str | None = None
    created_at: str


def _row_to_item(row) -> SubscriptionItem:
    return SubscriptionItem(
        id=int(row["id"]),
        bangumi_id=int(row["bangumi_id"]),
        title=str(row["title"]),
        poster_url=row["poster_url"],
        source=str(row["source"]),
        rss_url=str(row["rss_url"]),
        subgroup_filter=str(row["subgroup_filter"]),
        resolution_filter=str(row["resolution_filter"]),
        include_keywords=str(row["include_keywords"]),
        exclude_keywords=str(row["exclude_keywords"]),
        save_dir=str(row["save_dir"]),
        season=int(row["season"]),
        episode_offset=int(row["episode_offset"]),
        max_episode=int(row["max_episode"]),
        enabled=bool(row["enabled"]),
        search_keyword=str(row["search_keyword"]),
        last_checked_at=iso_utc(row["last_checked_at"]),
        last_check_status=row["last_check_status"],
        last_check_message=row["last_check_message"],
        created_at=iso_utc(row["created_at"]) or "",
    )


@router.get("", response_model=list[SubscriptionItem], summary="获取追番订阅列表")
async def list_subscriptions(request: Request) -> list[SubscriptionItem]:
    db = await connect(request.app.state.settings.db_path)
    try:
        async with db.execute("SELECT * FROM subscriptions ORDER BY id DESC") as cursor:
            rows = await cursor.fetchall()
    finally:
        await db.close()
    return [_row_to_item(row) for row in rows]


@router.post("", response_model=SubscriptionItem, status_code=201, summary="添加追番订阅")
async def create_subscription(
    request: Request, body: SubscriptionCreate
) -> SubscriptionItem:
    db = await connect(request.app.state.settings.db_path)
    try:
        async with db.execute(
            "SELECT id FROM subscriptions WHERE bangumi_id = ?", (body.bangumi_id,)
        ) as cursor:
            if await cursor.fetchone() is not None:
                raise HTTPException(status_code=409, detail="该番剧已经在追番列表中")

        try:
            cursor = await db.execute(
                """
                INSERT INTO subscriptions (
                    bangumi_id, title, poster_url, source, rss_url,
                    subgroup_filter, resolution_filter, include_keywords,
                    exclude_keywords, save_dir, season, enabled, search_keyword,
                    episode_offset, max_episode
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    body.bangumi_id,
                    body.title.strip(),
                    body.poster_url,
                    body.source,
                    body.rss_url.strip(),
                    body.subgroup_filter.strip(),
                    body.resolution_filter.strip(),
                    body.include_keywords.strip(),
                    body.exclude_keywords.strip(),
                    body.save_dir.strip(),
                    body.season,
                    1 if body.enabled else 0,
                    body.search_keyword.strip(),
                    body.episode_offset,
                    body.max_episode,
                ),
            )
        except sqlite3.IntegrityError as exc:  # 两个请求同时添加同一部番时，数据库的唯一约束兜底
            raise HTTPException(status_code=409, detail="该番剧已经在追番列表中") from exc
        sub_id = cursor.lastrowid
        await db.commit()

        async with db.execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)) as cur:
            row = await cur.fetchone()
    finally:
        await db.close()
    assert row is not None
    return _row_to_item(row)


@router.patch("/{sub_id}", response_model=SubscriptionItem, summary="更新追番规则或开关")
async def update_subscription(
    request: Request,
    body: SubscriptionUpdate,
    sub_id: int = Path(..., ge=1),
) -> SubscriptionItem:
    db = await connect(request.app.state.settings.db_path)
    try:
        async with db.execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)) as cursor:
            existing = await cursor.fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="追番订阅不存在")

        updates: dict[str, object] = {}
        if body.source is not None:
            updates["source"] = body.source
        if body.search_keyword is not None:
            updates["search_keyword"] = body.search_keyword.strip()
        if body.subgroup_filter is not None:
            updates["subgroup_filter"] = body.subgroup_filter.strip()
        if body.resolution_filter is not None:
            updates["resolution_filter"] = body.resolution_filter.strip()
        if body.include_keywords is not None:
            updates["include_keywords"] = body.include_keywords.strip()
        if body.exclude_keywords is not None:
            updates["exclude_keywords"] = body.exclude_keywords.strip()
        if body.save_dir is not None:
            updates["save_dir"] = body.save_dir.strip()
        if body.season is not None:
            updates["season"] = body.season
        if body.episode_offset is not None:
            updates["episode_offset"] = body.episode_offset
        if body.max_episode is not None:
            updates["max_episode"] = body.max_episode
        if body.enabled is not None:
            updates["enabled"] = 1 if body.enabled else 0

        # 规则、关键词、来源、季度或集数设置真的变了：已处理过的记录保留（不会重复下载），
        # 但下次检查重新按“第一次”处理，只下当前最新一集，不会补下所有旧集。
        # 保存时没改动的内容不算（前端会把整个表单发过来）。
        rule_fields = (
            "source", "search_keyword", "subgroup_filter", "resolution_filter",
            "include_keywords", "exclude_keywords", "season", "episode_offset", "max_episode",
        )
        if any(k in updates and updates[k] != existing[k] for k in rule_fields):
            updates["baseline_done"] = 0
            updates["start_episode"] = None
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            await db.execute(
                f"UPDATE subscriptions SET {set_clause}, revision = revision + 1 WHERE id = ?",
                (*updates.values(), sub_id),
            )
            await db.commit()

        async with db.execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)) as cur:
            row = await cur.fetchone()
    finally:
        await db.close()
    assert row is not None
    return _row_to_item(row)


@router.delete("/{sub_id}", summary="取消追番订阅")
async def delete_subscription(
    request: Request, sub_id: int = Path(..., ge=1)
) -> dict[str, str]:
    db = await connect(request.app.state.settings.db_path)
    try:
        cursor = await db.execute("DELETE FROM subscriptions WHERE id = ?", (sub_id,))
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="追番订阅不存在")
    finally:
        await db.close()
    return {"status": "deleted"}


class CheckResponse(BaseModel):
    status: str  # ok / error
    message: str
    downloaded: list[str] = []
    found: int = 0
    matched: int = 0


class CheckAllResponse(BaseModel):
    checked: int
    downloaded: int
    errors: int


@router.post("/check-all", response_model=CheckAllResponse, summary="立即检查所有追番订阅")
async def check_all_subscriptions(request: Request) -> CheckAllResponse:
    outcomes = await poll_all_subscriptions(request.app, pause_seconds=0)
    return CheckAllResponse(
        checked=len(outcomes),
        downloaded=sum(len(o.downloaded) for o in outcomes),
        errors=sum(1 for o in outcomes if o.status == "error"),
    )


@router.post("/{sub_id}/check", response_model=CheckResponse, summary="立即检查这个订阅有没有新集")
async def check_subscription(request: Request, sub_id: int = Path(..., ge=1)) -> CheckResponse:
    try:
        outcome = await poll_subscription(request.app, sub_id)
    except SubscriptionNotFound as exc:
        raise HTTPException(status_code=404, detail="追番订阅不存在") from exc
    return CheckResponse(
        status=outcome.status,
        message=outcome.message,
        downloaded=outcome.downloaded,
        found=outcome.found,
        matched=outcome.matched,
    )
