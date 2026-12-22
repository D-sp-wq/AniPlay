"""订阅规则：判断一条资源是否符合订阅设置，并从符合的资源里挑出该下载的。

这里全是纯函数（不碰网络、数据库、文件），方便单独测试。
规则一览（空的规则表示不限制）：
- 字幕组 / 清晰度：可以写多个，用逗号、顿号或分号隔开，写在前面的优先；
- 必须包含：每个词都要出现在标题里（空格或逗号隔开）；
- 排除：任意一个词出现就不要；
- 季度：资源标题里的季度必须等于订阅的季度；
- 集数：先按“集数偏移”换算（连续编号 38 → 本季第 10 集），超过“本季总话数”的不要；
- 合集（整季打包）和认不出集数的资源一律不自动下载，需要的话到详情页手动选。
"""

import re
from dataclasses import dataclass, field

from app.services.organizer import episode_number
from app.services.sources.base import ResourceItem

_LIST_SPLIT_RE = re.compile(r"[,，、;；]+")
_KEYWORD_SPLIT_RE = re.compile(r"[\s,，、;；]+")
_SUBGROUP_JOIN_RE = re.compile(r"[&＆/+×]")


def split_list(text: str) -> list[str]:
    """字幕组、清晰度这类“可以写多个”的设置：逗号 / 顿号 / 分号隔开。"""
    return [part.strip() for part in _LIST_SPLIT_RE.split(text or "") if part.strip()]


def split_keywords(text: str) -> list[str]:
    """关键词：空格也可以隔开。"""
    return [part.strip() for part in _KEYWORD_SPLIT_RE.split(text or "") if part.strip()]


_RESOLUTION_ALIASES = {"4k": "2160p", "uhd": "2160p", "2k": "1440p", "fhd": "1080p"}
_RESOLUTION_SIZE_RE = re.compile(r"^\d{3,4}\s*[x×]\s*(\d{3,4})$")


def normalize_resolution(text: str) -> str:
    """把各种写法统一成解析器输出的样子：1080 / 1080P / 1920x1080 → 1080p，4K → 2160p。"""
    value = text.strip().lower()
    size = _RESOLUTION_SIZE_RE.match(value)
    if size:
        return f"{size.group(1)}p"
    if value in _RESOLUTION_ALIASES:
        return _RESOLUTION_ALIASES[value]
    return f"{value}p" if value.isdigit() else value


def resource_key(item: ResourceItem) -> str:
    """资源的唯一标识：优先 info_hash，没有时用链接。"""
    return (item.info_hash or item.magnet or item.torrent_url or item.title).strip().lower()


def episode_key(raw: str | None, offset: int = 0) -> str | None:
    """集数的规范写法，用来判断“这一集有没有下过”。05 / 5 / 05v2 都是同一集。

    offset 是集数偏移：比偏移大的数字当作连续编号，减去偏移（offset=28 时 38 → 10）；
    不比偏移大的认为已经是本季编号（10 → 10），两种写法的同一集会得到同一个结果。
    小数集（12.5 这类总集篇）和认不出的返回 None。
    """
    number = episode_number(raw)
    if number is None:
        return None
    if offset > 0 and number > offset:
        number -= offset
    return str(number)


@dataclass(frozen=True)
class Rules:
    subgroups: list[str] = field(default_factory=list)
    resolutions: list[str] = field(default_factory=list)
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    season: int = 1
    episode_offset: int = 0
    max_episode: int = 0  # 0 表示不限制

    def episode_of(self, item: ResourceItem) -> str | None:
        return episode_key(item.parsed.episode, self.episode_offset)

    @classmethod
    def from_subscription(cls, row) -> "Rules":
        return cls(
            subgroups=split_list(row["subgroup_filter"]),
            resolutions=[normalize_resolution(r) for r in split_list(row["resolution_filter"])],
            include=split_keywords(row["include_keywords"]),
            exclude=split_keywords(row["exclude_keywords"]),
            season=int(row["season"] or 1),
            episode_offset=int(row["episode_offset"] or 0) if "episode_offset" in row.keys() else 0,
            max_episode=int(row["max_episode"] or 0) if "max_episode" in row.keys() else 0,
        )


def _subgroup_tokens(subgroup: str) -> set[str]:
    lowered = subgroup.strip().lower()
    tokens = {lowered}
    tokens.update(part.strip() for part in _SUBGROUP_JOIN_RE.split(lowered) if part.strip())
    return tokens


def default_subgroup_rank(subgroup: str | None) -> int:
    """未手动限定字幕组时的默认优先顺序（越小越优先，未命中返回 5）。"""
    if not subgroup:
        return 5
    lowered = subgroup.strip().lower()
    if "lolihouse" in lowered:
        return 0
    if "桜都" in lowered or "樱都" in lowered or "sakurato" in lowered:
        return 1
    if "ani" in _subgroup_tokens(subgroup):
        return 2
    if "喵萌奶茶屋" in lowered or "喵萌" in lowered or "nekomoe" in lowered:
        return 3
    if "北宇治" in lowered or "kitauji" in lowered:
        return 4
    return 5


def subgroup_rank(subgroup: str | None, wanted: list[str]) -> int | None:
    """字幕组在偏好列表里排第几（0 最优先）；不在列表里返回 None。"""
    if not subgroup:
        return None
    tokens = _subgroup_tokens(subgroup)
    for index, name in enumerate(wanted):
        if name.strip().lower() in tokens:
            return index
    return None


def reject_reason(item: ResourceItem, rules: Rules) -> str | None:
    """不符合规则时返回原因，符合返回 None。"""
    parsed = item.parsed
    if parsed.is_collection:
        return "合集"
    episode = rules.episode_of(item)
    if episode is None or int(episode) < 1:
        return "认不出集数"
    if parsed.season_explicit:
        if parsed.season != rules.season:
            return f"季度不符（资源是第 {parsed.season} 季）"
    elif rules.season > 1 and int(episode_number(parsed.episode) or 0) <= rules.episode_offset:
        return "未标季度且编号不超过前作，不能确认是本季资源"
    elif rules.season > 1 and rules.episode_offset <= 0:
        # 没写季度：订阅第 1 季时当作第 1 季；订阅后面的季度时，只有设了“集数偏移”（说明字幕组是连续编号）才认
        return f"没标明第几季，无法确认是第 {rules.season} 季（字幕组如果是连续编号，请设置集数偏移）"
    if rules.max_episode and int(episode) > rules.max_episode:
        return f"集数 {episode} 超过本季总话数 {rules.max_episode}（可能是连续编号，可设置集数偏移）"
    if rules.subgroups and subgroup_rank(parsed.subgroup, rules.subgroups) is None:
        return "字幕组不符"
    if rules.resolutions:
        if not parsed.resolution or normalize_resolution(parsed.resolution) not in rules.resolutions:
            return "清晰度不符"
    lowered = item.title.lower()
    for word in rules.include:
        if word.lower() not in lowered:
            return f"缺少关键词“{word}”"
    for word in rules.exclude:
        if word.lower() in lowered:
            return f"含有排除词“{word}”"
    return None


def filter_items(items: list[ResourceItem], rules: Rules) -> list[ResourceItem]:
    return [item for item in items if reject_reason(item, rules) is None]


def _preference(item: ResourceItem, index: int, rules: Rules) -> tuple[int, int, int]:
    if rules.subgroups:
        group = subgroup_rank(item.parsed.subgroup, rules.subgroups)
        group_score = group if group is not None else len(rules.subgroups)
    else:
        group_score = default_subgroup_rank(item.parsed.subgroup)
    res = 0
    if rules.resolutions and item.parsed.resolution:
        wanted = normalize_resolution(item.parsed.resolution)
        res = rules.resolutions.index(wanted) if wanted in rules.resolutions else len(rules.resolutions)
    return (group_score, res, index)


@dataclass
class Selection:
    to_download: list[ResourceItem] = field(default_factory=list)  # 按集数从小到大
    to_baseline: list[ResourceItem] = field(default_factory=list)  # 只记录、不下载
    deferred: int = 0  # 本次超过上限、留到下次的集数


def select_items(
    candidates: list[ResourceItem],
    rules: Rules,
    *,
    seen_resources: set[str],
    seen_episodes: set[str],
    first_run: bool,
    max_downloads: int = 3,
    start_episode: int = 0,
) -> Selection:
    """从已通过规则的资源里，挑出这次要下载的。

    - 资源或集数已经处理过的跳过（同一集不同字幕组、不同站点的版本只会下一次）；
    - 同一集有多个版本时，按字幕组、清晰度的偏好顺序选一个，再按出现顺序；
    - 第一次检查：只下载当前最新的一集，更早的集数只记录；
    - 之后每次最多下载 max_downloads 集，防止标题解析出错时一下子推送太多。
    """
    best: dict[str, tuple[tuple[int, int, int], ResourceItem]] = {}
    for index, item in enumerate(candidates):
        if resource_key(item) in seen_resources:
            continue
        key = rules.episode_of(item)
        if key is None or key in seen_episodes or int(key) < start_episode:
            continue
        rank = _preference(item, index, rules)
        current = best.get(key)
        if current is None or rank < current[0]:
            best[key] = (rank, item)

    def sort_key(key: str) -> tuple[int, str]:
        return (int(key), "") if key.isdigit() else (10**6, key)

    ordered = [best[key][1] for key in sorted(best, key=sort_key)]
    selection = Selection()
    if first_run:
        if ordered:
            latest = max(int(rules.episode_of(i) or 0) for i in candidates)
            if int(rules.episode_of(ordered[-1]) or 0) == latest:
                selection.to_download = [ordered.pop()]
            selection.to_baseline = ordered
    else:
        selection.to_download = ordered[:max_downloads]
        selection.deferred = max(0, len(ordered) - max_downloads)
    return selection
