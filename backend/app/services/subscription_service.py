"""订阅轮询：定时（或手动）检查每个订阅有没有新的一集，符合规则就推送给下载器。

单个订阅的流程：
1. 用搜索关键词（默认是番名）到资源站检索；
2. 按订阅规则过滤（见 subscription_rules.py）；
3. 去掉已经处理过的资源和集数；
4. 把剩下的推送给 qBittorrent，并记录下来（之后即使手动删了下载任务也不会重复下载）；
5. 记下检查时间与结果，追番页能看到。

某个订阅或某个资源站出错，只影响它自己，不会让整个服务或别的订阅停下来。
"""

import asyncio
import logging
import sqlite3
from dataclasses import dataclass, field
from typing import Any

import aiosqlite

from app.database import connect
from app.services.events import record_event
from app.services.download_service import (
    DuplicateDownload,
    InvalidDownloadTarget,
    SubscriptionChanged,
    push_download,
)
from app.services.downloaders import DownloaderError, TorrentRejected
from app.services.resource_warmup import DEEP_LIMIT
from app.services.settings_store import read_app_settings
from app.services.sources import search_resources
from app.services.sources.base import ResourceItem
from app.services.subject_matching import apply_match, get_match_info, merge_responses, wide_keyword
from app.services.subscription_rules import (
    Rules,
    episode_key,
    filter_items,
    resource_key,
    select_items,
)

logger = logging.getLogger("aniplay.subscriptions")

SEARCH_LIMIT = 100  # 每次检索最多看多少条（新集一般排在最前面）
SEARCH_TIMEOUT_SECONDS = 60  # 检索所有资源站的总时限（推送下载时不设总时限，避免做到一半被打断）


class SubscriptionNotFound(Exception):
    pass


@dataclass
class PollOutcome:
    status: str  # ok / error
    message: str
    downloaded: list[str] = field(default_factory=list)  # 本次推送下载的集数
    found: int = 0  # 检索到的资源条数
    matched: int = 0  # 符合规则的条数


def _episode_label(item: ResourceItem, rules: Rules) -> str:
    return f"第 {int(rules.episode_of(item) or 0):02d} 集"


async def _load_seen(
    db: aiosqlite.Connection, sub_id: int, rules: Rules
) -> tuple[set[str], set[str]]:
    """已处理过的资源 key 和集数：来自订阅记录表，以及这个订阅的所有下载任务。"""
    resources: set[str] = set()
    episodes: set[str] = set()
    async with db.execute(
        "SELECT resource_key, episode_key FROM subscription_seen WHERE subscription_id = ? AND season = ?",
        (sub_id, rules.season),
    ) as cursor:
        async for row in cursor:
            resources.add(str(row["resource_key"]))
            if row["episode_key"]:
                episodes.add(str(row["episode_key"]))
    async with db.execute(
        "SELECT episode FROM task_episodes WHERE subscription_id = ? AND season = ?", (sub_id, rules.season)
    ) as cursor:
        async for row in cursor:
            key = episode_key(row["episode"], 0)  # 已经是本季编号，不能再减一次偏移
            if key:
                episodes.add(key)
    # 其他来源已经下过的相同资源（比如手动下载），按 info_hash 全局排除
    async with db.execute("SELECT info_hash FROM download_tasks WHERE info_hash IS NOT NULL") as cursor:
        async for row in cursor:
            resources.add(str(row["info_hash"]).lower())
    return resources, episodes


async def _remember(
    db: aiosqlite.Connection, sub_id: int, rules: Rules, items: list[ResourceItem], kind: str
) -> None:
    for item in items:
        await db.execute(
            """
            INSERT OR IGNORE INTO subscription_seen
                (subscription_id, resource_key, episode_key, title, kind, season)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            # “失败”的资源不占用集数：同一集的其他版本下次还可以试
            (sub_id, resource_key(item), None if kind == "failed" else rules.episode_of(item), item.title, kind, rules.season),
        )


async def _record_result(
    db: aiosqlite.Connection, sub_id: int, outcome: PollOutcome, *, baseline_done: bool, revision: int | None = None
) -> None:
    await db.execute(
        """
        UPDATE subscriptions
        SET last_checked_at = CURRENT_TIMESTAMP,
            last_check_status = ?,
            last_check_message = ?,
            baseline_done = CASE WHEN ? THEN 1 ELSE baseline_done END
        WHERE id = ? AND (? IS NULL OR revision = ?)
        """,
        (outcome.status, outcome.message, 1 if baseline_done else 0, sub_id, revision, revision),
    )
    await db.commit()


async def poll_subscription(app: Any, sub_id: int) -> PollOutcome:
    """检查一个订阅。同一时间只会有一个检查在运行。"""
    async with app.state.poll_lock:
        return await _poll_locked(app, sub_id)


async def _fail(app: Any, sub_id: int, revision: int, message: str) -> PollOutcome:
    outcome = PollOutcome("error", message)
    db = await connect(app.state.settings.db_path)
    try:
        await _record_result(db, sub_id, outcome, baseline_done=False, revision=revision)
        async with db.execute("SELECT title, bangumi_id FROM subscriptions WHERE id = ?", (sub_id,)) as cur:
            sub = await cur.fetchone()
        if sub is not None:
            await record_event(
                db, "poll", f"《{sub['title']}》检查失败：{message}", level="error",
                subscription_id=sub_id, bangumi_id=sub["bangumi_id"],
            )
    finally:
        await db.close()
    return outcome


async def _poll_locked(app: Any, sub_id: int) -> PollOutcome:
    db_path = app.state.settings.db_path
    db = await connect(db_path)
    try:
        async with db.execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)) as cursor:
            sub = await cursor.fetchone()
        if sub is None:
            raise SubscriptionNotFound(sub_id)
        rules = Rules.from_subscription(sub)
        keyword = (sub["search_keyword"] or "").strip() or str(sub["title"])
        source = str(sub["source"] or "all")
        first_run = not bool(sub["baseline_done"])
        title = str(sub["title"])
        season = int(sub["season"] or 1)
        bangumi_id = int(sub["bangumi_id"])
    finally:
        await db.close()

    changed = PollOutcome("ok", "订阅已暂停或规则已变更，已停止本轮检查")
    if not sub["enabled"]:
        return changed

    # 片名带“第二赛段”之类后缀时，用去掉后缀的片名多搜一次（用户自己写了别的关键词就只搜那个）
    wide = wide_keyword(title) if keyword == title and not rules.episode_offset else None

    # 1. 检索（不占着数据库连接）
    def search(word: str, limit: int) -> Any:
        return search_resources(
            app.state.http_client,
            keyword=word,
            source=source if source in ("mikan", "dmhy") else "all",
            limit=limit,
        )

    try:
        jobs = [search(keyword, SEARCH_LIMIT)]
        if wide:
            jobs.append(search(wide, DEEP_LIMIT if first_run else SEARCH_LIMIT))
        response, *more = await asyncio.wait_for(asyncio.gather(*jobs), timeout=SEARCH_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        return await _fail(app, sub_id, sub["revision"], "检索超时，下次再试")
    except Exception as exc:  # 单个订阅出任何错都不能影响服务
        logger.warning("订阅 %s 检索失败：%s", title, exc)
        return await _fail(app, sub_id, sub["revision"], f"检索失败：{exc.__class__.__name__}")

    if not response.items and response.warnings and not (more and more[0].items):
        return await _fail(app, sub_id, sub["revision"], "资源站暂时连不上：" + "；".join(response.warnings))

    # 去掉同系列别的作品的资源；用户没填集数偏移时，按 Bangumi 的编号自动换算成本季集数
    info = await get_match_info(app, app.state.http_client, bangumi_id, title)
    # 没有编号差就分不清短片名搜到的是哪一部分，不能用来自动下载
    if more and info is not None and info.offset:
        response = merge_responses(response, more[0])
    found = len(response.items)
    response = apply_match(response, info, season=season, convert_episodes=not rules.episode_offset)
    candidates = filter_items(response.items, rules)

    db = await connect(db_path)
    try:
        seen_resources, seen_episodes = await _load_seen(db, sub_id, rules)
        selection = select_items(
            candidates,
            rules,
            seen_resources=seen_resources,
            seen_episodes=seen_episodes,
            first_run=first_run,
            start_episode=sub["start_episode"] or 0,
        )
        app_settings = await read_app_settings(db)

        downloaded: list[ResourceItem] = []
        rejected: list[ResourceItem] = []
        push_error: str | None = None
        for item in selection.to_download:
            target = item.magnet or item.torrent_url
            if not target:
                continue
            # 检查期间订阅可能被取消了：每次推送前确认一下，避免下载一个没人要的东西
            async with db.execute("SELECT enabled, revision FROM subscriptions WHERE id = ?", (sub_id,)) as cur:
                current = await cur.fetchone()
            if current is None:
                raise SubscriptionNotFound(sub_id)
            if not current["enabled"] or current["revision"] != sub["revision"]:
                return changed
            try:
                await push_download(
                    db,
                    app_settings,
                    http_client=app.state.http_client,
                    raw_title=item.title,
                    target=target,
                    bangumi_id=bangumi_id,
                    # 换算后的本季集数（写成 05 这样），整理时用它命名
                    episode=f"{int(rules.episode_of(item) or 0):02d}",
                    info_hash=item.info_hash,
                    subscription_id=sub_id,
                    show_title=title,
                    season=season,
                    revision=sub["revision"],
                )
                downloaded.append(item)
                # 推送成功后马上记下来并提交：就算后面被打断，也不会重复下载
                await _remember(db, sub_id, rules, [item], "downloaded")
                await db.commit()
            except SubscriptionChanged:
                return changed
            except DuplicateDownload:
                # 已经在下载列表里了，只需要记一笔避免以后再考虑它
                await _remember(db, sub_id, rules, [item], "downloaded")
                await db.commit()
            except (TorrentRejected, InvalidDownloadTarget) as exc:
                # 下载器拒绝了这一个种子：记成“失败”，以后不再试它，但不占用这一集
                # （同一集的其他版本下次还可以试），然后继续处理后面的集数
                logger.warning("订阅 %s：%s 被 qBittorrent 拒绝：%s", title, item.title, exc)
                await _remember(db, sub_id, rules, [item], "failed")
                await db.commit()
                rejected.append(item)
            except DownloaderError as exc:
                # 下载器连不上，后面的也不用试了；没记录的会在下次检查时重试
                push_error = str(exc)
                break
            except sqlite3.IntegrityError as exc:
                # 刚好在推送时订阅被取消了（外键失败）
                if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY:
                    raise SubscriptionNotFound(sub_id) from exc
                raise

        async with db.execute("SELECT enabled, revision FROM subscriptions WHERE id=?", (sub_id,)) as cur:
            latest = await cur.fetchone()
        if not latest:
            raise SubscriptionNotFound(sub_id)
        if not latest["enabled"] or latest["revision"] != sub["revision"]:
            return changed
        await _remember(db, sub_id, rules, selection.to_baseline, "baseline")
        await db.commit()
        for item in downloaded:
            await record_event(
                db, "download", f"《{title}》{_episode_label(item, rules)} 已开始下载",
                subscription_id=sub_id, bangumi_id=bangumi_id,
            )
        for item in rejected:
            await record_event(
                db, "download", f"《{title}》{_episode_label(item, rules)} 被 qBittorrent 拒绝，请手动处理",
                level="warn", subscription_id=sub_id, bangumi_id=bangumi_id,
            )
        if push_error:
            await record_event(
                db, "download", f"《{title}》推送下载失败：{push_error}", level="error",
                subscription_id=sub_id, bangumi_id=bangumi_id,
            )

        parts = [f"检索到 {found} 条，符合规则 {len(candidates)} 条"]
        if downloaded:
            labels = "、".join(_episode_label(i, rules) for i in downloaded)
            parts.append(f"已推送下载：{labels}")
        elif not push_error and not rejected:
            parts.append("没有新的集数")
        if selection.to_baseline:
            parts.append(f"另有 {len(selection.to_baseline)} 集旧资源只记录不下载")
        if rejected:
            names = "、".join(_episode_label(i, rules) for i in rejected)
            parts.append(f"{names}被 qBittorrent 拒绝（链接失效或已在 qBittorrent 里），请手动处理")
        if selection.deferred:
            parts.append(f"还有 {selection.deferred} 集留到下次")
        if response.warnings:
            parts.append("部分资源站不可用：" + "；".join(response.warnings))
        if push_error:
            parts.append(f"下载器出错：{push_error}")

        # 只有追番起点至末集全部下载完才暂停；基线、已推送和失败都不算。
        start = sub["start_episode"]
        if first_run and candidates and not push_error:
            start = max(int(rules.episode_of(i)) for i in candidates)
            await db.execute("UPDATE subscriptions SET start_episode=? WHERE id=? AND revision=?",
                             (start, sub_id, sub["revision"]))
        if rules.max_episode and start and start <= rules.max_episode and not push_error:
            async with db.execute(
                """SELECT episode FROM task_episodes WHERE subscription_id=? AND season=?
                   AND status IN ('completed','organized') AND organize_status != 'failed' """,
                (sub_id, season),
            ) as cur:
                completed = {episode_key(row["episode"]) async for row in cur}
            if all(str(i) in completed for i in range(start, rules.max_episode + 1)):
                await db.execute("UPDATE subscriptions SET enabled=0 WHERE id=? AND revision=?",
                                 (sub_id, sub["revision"]))
                parts.append(f"第 {rules.max_episode} 集已下载，本季追完了，已自动暂停追踪")
                await record_event(
                    db, "poll", f"《{title}》本季追完了，已自动暂停追踪",
                    subscription_id=sub_id, bangumi_id=bangumi_id,
                )

        outcome = PollOutcome(
            status="error" if push_error else "ok",
            message="，".join(parts),
            downloaded=[_episode_label(i, rules) for i in downloaded],
            found=found,
            matched=len(candidates),
        )
        # 至少有一条资源符合规则，才算建立好了“已有集数”的基线；
        # 否则下次还按“第一次”处理（只下最新一集），避免关键词写错后一口气补下所有旧集
        await _record_result(
            db, sub_id, outcome, baseline_done=bool(candidates) and push_error is None, revision=sub["revision"]
        )
        return outcome
    finally:
        await db.close()


async def poll_all_subscriptions(app: Any, pause_seconds: float = 2.0) -> list[PollOutcome]:
    """检查所有开启中的订阅（定时任务和“全部检查”按钮共用）。"""
    db = await connect(app.state.settings.db_path)
    try:
        async with db.execute("SELECT id, title FROM subscriptions WHERE enabled = 1 ORDER BY id") as cursor:
            rows = await cursor.fetchall()
    finally:
        await db.close()

    outcomes: list[PollOutcome] = []
    for index, row in enumerate(rows):
        if index and pause_seconds:
            await asyncio.sleep(pause_seconds)  # 对资源站客气一点
        try:
            outcomes.append(await poll_subscription(app, int(row["id"])))
        except SubscriptionNotFound:
            continue  # 检查期间被取消订阅了
        except Exception:
            logger.exception("检查订阅 %s 时出现意外错误", row["title"])
    return outcomes


async def poll_job(app: Any) -> None:
    """定时任务入口：不让任何异常逃出去。"""
    try:
        outcomes = await poll_all_subscriptions(app)
    except Exception:
        logger.exception("订阅轮询失败")
        return
    downloaded = sum(len(o.downloaded) for o in outcomes)
    logger.info("订阅轮询完成：检查 %d 个订阅，推送 %d 集下载", len(outcomes), downloaded)
