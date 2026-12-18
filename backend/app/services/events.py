"""活动记录：下载、整理、订阅检查里“发生了什么”，界面的活动页和提示都靠它。"""

import logging
from typing import Any

import aiosqlite

logger = logging.getLogger("aniplay.events")

_KEEP_LATEST = 500


async def record_event(
    db: aiosqlite.Connection,
    kind: str,
    message: str,
    *,
    level: str = "info",
    bangumi_id: int | None = None,
    subscription_id: int | None = None,
    task_id: int | None = None,
) -> None:
    """写一条活动记录。记录失败只写日志，绝不能影响正事。"""
    try:
        if subscription_id is not None or task_id is not None:
            # 同一件事反复发生（比如资源站一直连不上）只记一次，别刷屏；隔了几个小时再发生就重新记
            async with db.execute(
                """
                SELECT message FROM events
                WHERE kind = ? AND subscription_id IS ? AND task_id IS ?
                  AND created_at > datetime('now', '-6 hours')
                ORDER BY id DESC LIMIT 1
                """,
                (kind, subscription_id, task_id),
            ) as cur:
                last = await cur.fetchone()
            if last is not None and last["message"] == message[:500]:
                return
        await db.execute(
            """
            INSERT INTO events (level, kind, message, bangumi_id, subscription_id, task_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (level, kind, message[:500], bangumi_id, subscription_id, task_id),
        )
        await db.execute(
            "DELETE FROM events WHERE id <= (SELECT MAX(id) FROM events) - ?", (_KEEP_LATEST,)
        )
        await db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("写活动记录失败")


async def record_event_for_path(db_path: Any, kind: str, message: str, **kwargs: Any) -> None:
    from app.database import connect

    db = await connect(db_path)
    try:
        await record_event(db, kind, message, **kwargs)
    finally:
        await db.close()
