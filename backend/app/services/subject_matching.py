"""判断一条资源是不是“这部番”的，并把连续编号换算成本季第几集。

资源站只能按片名搜索，会带来两个问题：
- 续作有两种编号：《药屋少女的呢喃 第三季》有的字幕组写 01，有的接着前两季写 49，其实是同一集；
- 片名是别的作品的一部分：搜《JOJO的奇妙冒险》，出来的可能全是《飙马野郎 JOJO的奇妙冒险》。

这里用 Bangumi 的资料解决：每一话都有“总第几话 / 本季第几话”，两者相减就是编号差；
片名里包含本片名的其他条目（同系列作品）多出来的那部分字，就是认出“别的作品”的依据。

拿不到 Bangumi 资料时原样返回，不影响搜索。
"""

import asyncio
import html
import logging
import re
import unicodedata
from datetime import timedelta
from typing import Any

import httpx
from fastapi import FastAPI
from pydantic import BaseModel, ValidationError

from app.database import connect
from app.services.bangumi import SEARCH_URL
from app.services.cache import read_cache, write_cache
from app.services.organizer import episode_number
from app.services.parser import parse_season
from app.services.sources.base import ResourceItem, ResourceSearchResponse

logger = logging.getLogger(__name__)

EPISODES_URL = "https://api.bgm.tv/v0/episodes"
RELATIONS_URL = "https://api.bgm.tv/v0/subjects/{subject_id}/subjects"
CACHE_TTL = timedelta(hours=24)

# 只表示“第几季 / 什么形式”的词，不能用来区分作品
_GENERIC_WORD_RE = re.compile(
    r"^(?:第.*|part|season|s?\d+|\d+(?:st|nd|rd|th)|[ivx]+|tv|ova|oad|sp|movie|the|"
    r"剧场版|劇場版|电影|電影|总集篇|總集篇|特别篇|特別篇|番外篇|.*版)$",
    re.IGNORECASE,
)
_LATIN_NAME_RE = re.compile(r"[/／]\s*([A-Za-z][^\[\]【】/／]*)")
_EPISODE_TAIL_RE = re.compile(r"\s+-\s+\d.*$")


class MatchInfo(BaseModel):
    title: str = ""
    base_title: str = ""  # 去掉“第三季”之类以后的片名
    season: int = 1
    offset: int = 0  # 总编号比本季编号大多少；0 表示没有连续编号
    total: int = 0
    has_sequel: bool = False  # 已经有续作条目：比本季最后一话还大的编号是续作的
    other_works: list[str] = []  # 出现这些字的资源属于同系列的别的作品


def normalize(text: str) -> str:
    """只留下文字和数字，方便比较（忽略大小写、空格、标点和全角半角）。"""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold() if ch.isalnum())


def _is_simplified(ch: str) -> bool:
    """GB2312 只收简体字，编不进去的（風、馬）就是繁体或日文汉字。"""
    try:
        ch.encode("gb2312")
        return True
    except UnicodeEncodeError:
        return False


def _same(text: str, phrase: str) -> bool:
    """等长的两段字是否一样；繁体字和简体字对不上时放过，但至少要有一半的字完全相同。"""
    equal = 0
    for a, b in zip(text, phrase, strict=True):
        if a == b:
            equal += 1
        elif _is_simplified(a):
            return False
    return equal * 2 >= len(phrase)


def contains(text: str, phrase: str) -> bool:
    """text 里有没有 phrase（都先经过 normalize），“黃金之風”也算有“黄金之风”。"""
    if not phrase or phrase in text:
        return bool(phrase)
    if phrase.isascii() or _is_simplified(text):
        return False
    size = len(phrase)
    return any(_same(text[i:i + size], phrase) for i in range(len(text) - size + 1))


def base_title(title: str) -> str:
    words = title.split()
    while len(words) > 1 and _GENERIC_WORD_RE.match(words[-1]):
        words.pop()
    return " ".join(words)


def wide_keyword(title: str) -> str | None:
    """片名带“第二&第三赛段”这类少见的后缀时，返回去掉后缀的片名，用来多搜一次。

    很多字幕组的标题不写这种后缀，只搜完整片名会漏掉它们。“第三季”几乎都会写，
    去掉反而会混进别的季，所以不算。搜到的结果要有编号差（offset）才能分清是哪一部分的。
    """
    base = base_title(title)
    suffix = title.split()[len(base.split()):]
    if not suffix or parse_season(title) or not all(word.startswith("第") for word in suffix):
        return None
    return base if len(normalize(base)) >= 2 else None


def merge_responses(first: ResourceSearchResponse, second: ResourceSearchResponse) -> ResourceSearchResponse:
    """合并两次检索，同一个种子只留一条。返回新对象，不改动缓存里的原结果。"""
    seen = {i.info_hash for i in first.items if i.info_hash}
    return first.model_copy(update={
        "items": [*first.items, *(i for i in second.items if not i.info_hash or i.info_hash not in seen)],
        "warnings": list(dict.fromkeys([*first.warnings, *second.warnings])),
        "subgroups": sorted({*first.subgroups, *second.subgroups}),
        "resolutions": list(dict.fromkeys([*first.resolutions, *second.resolutions])),
    })


def _names(raw: dict[str, Any]) -> list[str]:
    """条目的全部名字：中文名、原名、别名。"""
    names = [raw.get("name_cn"), raw.get("name")]
    for row in raw.get("infobox") or []:
        if isinstance(row, dict) and row.get("key") == "别名":
            value = row.get("value")
            entries = value if isinstance(value, list) else [value]
            names.extend(e.get("v") if isinstance(e, dict) else e for e in entries)
    return [html.unescape(str(n)) for n in names if n]


def find_other_works(subject_id: int, title: str, subjects: list[dict[str, Any]]) -> list[str]:
    """从同名搜索结果里，找出能认出“别的作品”的字样（如“飙马野郎”）。"""
    base = base_title(title)
    if len(normalize(base)) < 2:
        return []
    own = normalize(title) + "|" + "|".join(
        normalize(n) for s in subjects if s.get("id") == subject_id for n in _names(s)
    )
    found: list[str] = []
    for subject in subjects:
        name = html.unescape(str(subject.get("name_cn") or ""))
        if subject.get("id") == subject_id or base.casefold() not in name.casefold():
            continue
        for part in re.split(re.escape(base), name, flags=re.IGNORECASE):
            words = [w for w in part.split() if not _GENERIC_WORD_RE.match(w)]
            phrase = " ".join(words).strip(" ：:·-～~")
            key = normalize(phrase)
            # 太短的字样容易误伤，纯英文的要更长一些
            if len(key) < (5 if key.isascii() else 2) or key in own or phrase in found:
                continue
            found.append(phrase)
    return found


async def _fetch_info(client: httpx.AsyncClient, subject_id: int, title: str) -> MatchInfo:
    async def episodes() -> Any:
        response = await client.get(EPISODES_URL, params={"subject_id": subject_id, "type": 0, "limit": 1})
        response.raise_for_status()
        return response.json()

    async def same_name() -> Any:
        response = await client.post(
            SEARCH_URL,
            params={"limit": 20, "offset": 0},
            json={"keyword": base_title(title), "filter": {"type": [2]}},
        )
        response.raise_for_status()
        return response.json()

    async def related() -> Any:
        response = await client.get(RELATIONS_URL.format(subject_id=subject_id))
        response.raise_for_status()
        return response.json()

    episode_data, search_data, relations = await asyncio.gather(episodes(), same_name(), related())
    subjects = [s for s in search_data.get("data") or [] if isinstance(s, dict)]
    planned = next((int(s.get("eps") or 0) for s in subjects if s.get("id") == subject_id), 0)
    first = (episode_data.get("data") or [{}])[0]
    number, total_number = first.get("ep") or 0, first.get("sort") or 0
    return MatchInfo(
        title=title,
        base_title=base_title(title),
        season=parse_season(title) or 1,
        offset=max(0, int(total_number) - int(number)) if number else 0,
        total=max(planned, int(episode_data.get("total") or 0)),
        has_sequel=any(r.get("relation") == "续集" and r.get("type") == 2 for r in relations if isinstance(r, dict)),
        other_works=find_other_works(subject_id, title, subjects),
    )


async def get_match_info(app: FastAPI, client: httpx.AsyncClient, subject_id: int, title: str) -> MatchInfo | None:
    """读取比对资料（记一天）。Bangumi 连不上时用旧资料，没有旧资料返回 None。"""
    key = f"bangumi:match:v2:{subject_id}"
    db = await connect(app.state.settings.db_path)
    try:
        entry = await read_cache(db, key)
    finally:
        await db.close()
    cached: MatchInfo | None = None
    if entry is not None:
        try:
            cached = MatchInfo.model_validate_json(entry.payload)
        except ValidationError:
            cached = None
        if cached is not None and cached.title != title:
            cached = None
        if cached is not None and entry.is_fresh():
            return cached
    try:
        info = await _fetch_info(client, subject_id, title)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
        logger.warning("读取《%s》的 Bangumi 集数资料失败：%s", title, exc.__class__.__name__)
        return cached
    db = await connect(app.state.settings.db_path)
    try:
        await write_cache(db, key, info.model_dump_json(), CACHE_TTL)
    finally:
        await db.close()
    return info


def _latin_name(title: str) -> str:
    match = _LATIN_NAME_RE.search(title)
    return normalize(_EPISODE_TAIL_RE.sub("", match.group(1))) if match else ""


def _drop_other_works(items: list[ResourceItem], info: MatchInfo) -> list[ResourceItem]:
    keys = [normalize(p) for p in info.other_works]
    if not keys:
        return items
    others = {id(i) for i in items if any(contains(title, k) for title in [normalize(i.title)] for k in keys)}
    # 有的标题只写外文名：和已经认出的外文名一样，也是同一部作品
    foreign = {name for i in items if id(i) in others and len(name := _latin_name(i.title)) >= 8}
    base = normalize(info.base_title)
    return [
        i for i in items
        if id(i) not in others and (_latin_name(i.title) not in foreign or _is_plain_title(i, base))
    ]


def _is_plain_title(item: ResourceItem, base: str) -> bool:
    """标题里斜杠前面就是本片名，没有多出别的字。"""
    head = re.split(r"[/／]", re.sub(r"^\s*[\[【][^\]】]*[\]】]", "", item.title))[0]
    name = normalize(head)
    return len(name) == len(base) and contains(name, base)


def _to_season_episodes(items: list[ResourceItem], info: MatchInfo, season: int) -> list[ResourceItem]:
    offset, total = info.offset, info.total
    if offset <= 0:
        return items

    # 前作集数比本季少时，13 可能是“本季第 13 集”也可能是连续编号；
    # 同一个字幕组发过更小的编号（如 S2 - 01），说明它用的是本季编号
    local_groups = {
        i.parsed.subgroup for i in items
        if i.parsed.season_explicit and i.parsed.season == season
        and 0 < (episode_number(i.parsed.episode) or 0) <= offset
    }
    result = []
    for item in items:
        parsed = item.parsed
        number = episode_number(parsed.episode)
        if number is None or (parsed.season_explicit and parsed.season != season):
            result.append(item)
            continue
        if number <= offset:
            if parsed.season_explicit:
                result.append(item)  # 写明了季度的小编号，就是本季第几集
            # 没写季度的小编号是前作的，不属于这一季
            continue
        if parsed.season_explicit and number <= total and parsed.subgroup in local_groups:
            result.append(item)
            continue
        result.append(item.model_copy(update={"parsed": parsed.model_copy(update={
            "episode": f"{number - offset:02d}", "season": season, "season_explicit": True,
        })}))
    return result


def _drop_sequel_episodes(items: list[ResourceItem], info: MatchInfo, season: int) -> list[ResourceItem]:
    """第一季共 24 话，没写季度的“- 53”其实是第三季的。只在已经有续作时这样判断，免得误伤还在播的长篇。"""
    if not info.has_sequel or not info.total:
        return items
    last = info.offset + info.total

    def belongs(item: ResourceItem) -> bool:
        parsed = item.parsed
        if (episode_number(parsed.episode) or 0) <= last:
            return True
        # 别的季由页面和追番规则去筛。标题写着这一部、编号却超出的也不留：
        # “第一赛段 - 02”其实是第二赛段的第 1 集（第一赛段只有 1 集），字幕组写错了
        return parsed.season_explicit and parsed.season != season

    return [i for i in items if belongs(i)]


def usable_count(items: list[ResourceItem], season: int) -> int:
    """没有写明是别的季的条数。"""
    return sum(not i.parsed.season_explicit or i.parsed.season == season for i in items)


def apply_match(
    response: ResourceSearchResponse,
    info: MatchInfo | None,
    *,
    season: int | None = None,
    convert_episodes: bool = True,
) -> ResourceSearchResponse:
    """去掉别的作品的资源，并换算集数。返回新对象，不改动缓存里的原结果。"""
    if info is None:
        return response
    kept = _drop_other_works(response.items, info)
    hidden = len(response.items) - len(kept)
    if convert_episodes:
        season = season or info.season
        kept = _to_season_episodes(_drop_sequel_episodes(kept, info, season), info, season)
    return response.model_copy(update={"items": kept, "hidden_other_works": hidden})
