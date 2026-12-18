"""中文字幕组番剧标题解析引擎。

从字幕组发布的资源标题中提取：字幕组、番名、季度、集数、分辨率、视频编码、字幕形式及是否合集。
设计参考 AutoBangumi (MIT) 的规则思路，保持轻量纯正则实现，无需原生编译依赖。
"""

import re

from pydantic import BaseModel

_CHINESE_NUMS = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}

_SUBGROUP_RE = re.compile(r"^\s*[\[【]([^\]】]{1,40})[\]】]")

_RESOLUTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?:2160[pP]|4K)", re.IGNORECASE), "2160p"),
    (re.compile(r"(?:1080[pP]|1920x1080)", re.IGNORECASE), "1080p"),
    (re.compile(r"(?:720[pP]|1280x720)", re.IGNORECASE), "720p"),
]

_CODEC_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?:HEVC|x265|H\.?265)", re.IGNORECASE), "HEVC"),
    (re.compile(r"(?:AVC|x264|H\.?264)", re.IGNORECASE), "AVC"),
    (re.compile(r"\bAV1\b", re.IGNORECASE), "AV1"),
]

_SUBTITLE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"简日双语|简日内嵌|简日内封|简日", re.IGNORECASE), "简日"),
    (re.compile(r"繁日双语|繁日内嵌|繁日内封|繁日", re.IGNORECASE), "繁日"),
    (re.compile(r"简繁内封|简繁双语|简繁", re.IGNORECASE), "简繁"),
    (re.compile(r"简体|简中|\bCHS\b|\bGB\b", re.IGNORECASE), "简体"),
    (re.compile(r"繁体|繁中|\bCHT\b|\bBIG5\b", re.IGNORECASE), "繁体"),
]

_SEASON_RE = re.compile(
    r"(?:\bS(?:eason)?\s*0?(\d{1,2})\b|第([一二三四五六七八九十\d]{1,2})[季部期])",
    re.IGNORECASE,
)

_COLLECTION_RE = re.compile(
    r"(?:\b\d{1,3}\s*[-~～]\s*\d{1,3}\b|全\s*\d{1,3}\s*[话集話]|合集|Complete|BD[- ]?Box)",
    re.IGNORECASE,
)

_EPISODE_PATTERNS: list[re.Pattern[str]] = [
    # 常见标准格式：- 05 / - 05v2 / [05] / [05v2]
    re.compile(r"(?:^|\s)-\s*(\d{1,3}(?:\.\d)?(?:v\d)?)\s*(?=[\[\(（\s]|$)", re.IGNORECASE),
    re.compile(r"[\[【](\d{1,3}(?:\.\d)?(?:v\d)?)[\]】]", re.IGNORECASE),
    re.compile(r"\bEP?(\d{1,3}(?:\.\d)?(?:v\d)?)\b", re.IGNORECASE),
    re.compile(r"第\s*(\d{1,3}(?:\.\d)?)\s*[话集話]"),
]

_TECH_BRACKET_RE = re.compile(r"[\[【][^\]】]*(?:1080|720|2160|4K|MP4|MKV|HEVC|AVC|x264|x265|H264|H265|AAC|FLAC|简|繁|CHS|CHT|BIG5|GB|WebRip|Baha|CR|B-Global|NF|AMZN)[^\]】]*[\]】]", re.IGNORECASE)
_CLEAN_EP_TAIL_RE = re.compile(r"\s*-\s*\d{1,3}(?:\.\d)?(?:v\d)?\s*.*$", re.IGNORECASE)


class ParsedTitle(BaseModel):
    subgroup: str | None = None
    title: str
    season: int = 1
    episode: str | None = None
    resolution: str | None = None
    codec: str | None = None
    subtitle: str | None = None
    is_collection: bool = False


def _match_first(patterns: list[tuple[re.Pattern[str], str]], text: str) -> str | None:
    for pattern, label in patterns:
        if pattern.search(text):
            return label
    return None


def _parse_season(text: str) -> int:
    match = _SEASON_RE.search(text)
    if not match:
        return 1
    raw_num = match.group(1) or match.group(2)
    if not raw_num:
        return 1
    if raw_num.isdigit():
        return max(1, int(raw_num))
    return _CHINESE_NUMS.get(raw_num, 1)


def _parse_episode(text: str, is_collection: bool) -> str | None:
    if is_collection:
        return None
    for pattern in _EPISODE_PATTERNS:
        match = pattern.search(text)
        if match:
            ep = match.group(1)
            # 避免把 720 / 1080 / 264 / 265 误识别为集数
            digits = re.sub(r"[^\d]", "", ep.split("v")[0].split(".")[0])
            if digits and int(digits) in (264, 265, 480, 720, 1080, 2160):
                continue
            return ep.zfill(2) if ep.isdigit() and len(ep) == 1 else ep
    return None


def _extract_clean_title(raw_title: str, subgroup: str | None) -> str:
    text = raw_title.strip()
    if subgroup:
        text = _SUBGROUP_RE.sub("", text, count=1).strip()
    text = _TECH_BRACKET_RE.sub("", text)
    text = _CLEAN_EP_TAIL_RE.sub("", text)
    # 去掉末尾残留的 [05] 或 (2026)
    text = re.sub(r"[\[【]\d{1,3}(?:v\d)?[\]】]\s*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s{2,}", " ", text).strip(" -_/")
    return text or raw_title.strip()


def parse_title(raw_title: str) -> ParsedTitle:
    """解析字幕组资源标题，提取结构化元数据。"""
    cleaned = raw_title.strip()
    sub_match = _SUBGROUP_RE.match(cleaned)
    subgroup = sub_match.group(1).strip() if sub_match else None

    resolution = _match_first(_RESOLUTION_PATTERNS, cleaned)
    codec = _match_first(_CODEC_PATTERNS, cleaned)
    subtitle = _match_first(_SUBTITLE_PATTERNS, cleaned)
    season = _parse_season(cleaned)
    is_collection = bool(_COLLECTION_RE.search(cleaned))
    episode = _parse_episode(cleaned, is_collection)
    title = _extract_clean_title(cleaned, subgroup)

    return ParsedTitle(
        subgroup=subgroup,
        title=title,
        season=season,
        episode=episode,
        resolution=resolution,
        codec=codec,
        subtitle=subtitle,
        is_collection=is_collection,
    )
