"""追番订阅管理接口。"""

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, Field

from app.database import connect

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions"])


class SubscriptionCreate(BaseModel):
    bangumi_id: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=200)
    poster_url: str | None = None
    source: str = "mikan"
    rss_url: str = ""
    subgroup_filter: str = ""
    resolution_filter: str = ""
    include_keywords: str = ""
    exclude_keywords: str = ""
    save_dir: str = ""
    season: int = Field(1, ge=1, le=99)
    enabled: bool = True


class SubscriptionUpdate(BaseModel):
    subgroup_filter: str | None = None
    resolution_filter: str | None = None
    include_keywords: str | None = None
    exclude_keywords: str | None = None
    save_dir: str | None = None
    season: int | None = Field(default=None, ge=1, le=99)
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
    enabled: bool
    last_checked_at: str | None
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
        enabled=bool(row["enabled"]),
        last_checked_at=row["last_checked_at"],
        created_at=str(row["created_at"]),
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

        cursor = await db.execute(
            """
            INSERT INTO subscriptions (
                bangumi_id, title, poster_url, source, rss_url,
                subgroup_filter, resolution_filter, include_keywords,
                exclude_keywords, save_dir, season, enabled
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                body.bangumi_id,
                body.title.strip(),
                body.poster_url,
                body.source.strip() or "mikan",
                body.rss_url.strip(),
                body.subgroup_filter.strip(),
                body.resolution_filter.strip(),
                body.include_keywords.strip(),
                body.exclude_keywords.strip(),
                body.save_dir.strip(),
                body.season,
                1 if body.enabled else 0,
            ),
        )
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
        if body.enabled is not None:
            updates["enabled"] = 1 if body.enabled else 0

        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            await db.execute(
                f"UPDATE subscriptions SET {set_clause} WHERE id = ?",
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
