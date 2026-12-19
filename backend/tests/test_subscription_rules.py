"""订阅规则测试：用样例 RSS 标题验证过滤与挑选逻辑。"""

import pytest

from app.services.parser import parse_title
from app.services.sources.base import ResourceItem
from app.services.subscription_rules import (
    Rules,
    episode_key,
    filter_items,
    reject_reason,
    resource_key,
    select_items,
    split_keywords,
    split_list,
)


def item(title: str, info_hash: str | None = None, source: str = "mikan") -> ResourceItem:
    return ResourceItem(
        source=source,
        title=title,
        magnet=f"magnet:?xt=urn:btih:{info_hash}" if info_hash else None,
        torrent_url=None if info_hash else f"https://example.com/{abs(hash(title))}.torrent",
        info_hash=info_hash,
        parsed=parse_title(title),
    )


# 一个模拟的 RSS 搜索结果：多个字幕组、多种清晰度、合集、别的季度
SAMPLE = [
    item("[ANi] 葬送的芙莉莲 - 07 [1080P][Baha][WEB-DL][AAC AVC][CHT]", "1" * 40),
    item("[LoliHouse] 葬送的芙莉莲 / Sousou no Frieren - 07 [WebRip 1080p HEVC-10bit AAC][简繁内封字幕]", "2" * 40),
    item("[LoliHouse] 葬送的芙莉莲 / Sousou no Frieren - 07 [WebRip 720p HEVC-10bit AAC][简繁内封字幕]", "3" * 40),
    item("[喵萌奶茶屋&LoliHouse] 葬送的芙莉莲 - 06 [WebRip 1080p HEVC-10bit AAC][简繁内封字幕]", "4" * 40),
    item("[Skymoon-Raws] 葬送的芙莉莲 第二季 - 03 [1080p]", "5" * 40),
    item("[某组] 葬送的芙莉莲 [01-28 合集][1080p]", "6" * 40),
    item("[某组] 葬送的芙莉莲 特别篇 [1080p]", "7" * 40),
]


def titles(items):
    return [i.title for i in items]


def test_split_helpers_handle_chinese_punctuation():
    assert split_list("ANi，LoliHouse、喵萌奶茶屋; Lilith-Raws") == ["ANi", "LoliHouse", "喵萌奶茶屋", "Lilith-Raws"]
    assert split_list("") == []
    assert split_keywords("简繁  CHT,内封") == ["简繁", "CHT", "内封"]


def test_episode_key_treats_versions_and_padding_as_same_episode():
    assert episode_key("05") == episode_key("5") == episode_key("05v2") == "5"
    assert episode_key(None) is None


def test_episode_key_rejects_decimal_recap_episodes():
    assert episode_key("12.5") is None
    sample = item("[G] 某番 - 12.5 [1080p]", "a" * 40)
    assert reject_reason(sample, Rules()) == "认不出集数"


def test_episode_offset_maps_continuous_numbering_to_season_numbers():
    # 前作 28 集：连续编号 38 就是本季第 10 集；已经是本季编号的 10 保持不变
    assert episode_key("38", offset=28) == "10"
    assert episode_key("10", offset=28) == "10"
    assert episode_key("28", offset=28) == "28"
    assert episode_key("38") == "38"


def test_max_episode_rejects_numbers_beyond_the_season():
    rules = Rules(season=2, max_episode=10)
    absolute = item("[G] 某番 第二季 - 38 [1080p]", "a" * 40)
    relative = item("[G] 某番 第二季 - 10 [1080p]", "b" * 40)
    assert "超过本季总话数" in reject_reason(absolute, rules)
    assert reject_reason(relative, rules) is None
    # 设了偏移后，连续编号能被识别成本季集数
    with_offset = Rules(season=2, max_episode=10, episode_offset=28)
    assert reject_reason(absolute, with_offset) is None
    assert with_offset.episode_of(absolute) == "10"


def test_same_episode_with_both_numbering_styles_is_selected_once():
    rules = Rules(season=2, max_episode=10, episode_offset=28)
    items = [
        item("[绿茶字幕组] 某番 第二季 [38][WebRip][1080p]", "a" * 40),
        item("[jibaketa合成] 某番 第二季 - 10 END [1080p]", "b" * 40),
        item("[绿茶字幕组] 某番 第二季 [37][WebRip][1080p]", "c" * 40),
    ]
    selection = select_items(
        filter_items(items, rules), rules, seen_resources=set(), seen_episodes=set(), first_run=False
    )
    assert [rules.episode_of(i) for i in selection.to_download] == ["9", "10"]


@pytest.mark.parametrize(
    ("written", "expected"),
    [("1080", "1080p"), ("1080P", "1080p"), ("4K", "2160p"), ("4k", "2160p"), ("1920x1080", "1080p"),
     ("1920X1080", "1080p"), ("1280×720", "720p"), ("720p", "720p")],
)
def test_resolution_spellings_are_normalized(written, expected):
    from app.services.subscription_rules import normalize_resolution

    assert normalize_resolution(written) == expected


def test_no_rules_accepts_only_single_episodes_of_the_right_season():
    result = filter_items(SAMPLE, Rules())
    assert len(result) == 4  # 排除了：第二季、合集、认不出集数的特别篇
    assert reject_reason(SAMPLE[4], Rules()) == "季度不符（资源是第 2 季）"
    assert reject_reason(SAMPLE[5], Rules()) == "合集"
    assert reject_reason(SAMPLE[6], Rules()) == "认不出集数"


def test_season_rule_selects_the_matching_season():
    result = filter_items(SAMPLE, Rules(season=2))
    assert titles(result) == [SAMPLE[4].title]


def test_subgroup_filter_is_case_insensitive_and_understands_joined_groups():
    assert titles(filter_items(SAMPLE, Rules(subgroups=["ani"]))) == [SAMPLE[0].title]
    # 联合发布的 "喵萌奶茶屋&LoliHouse" 也算 LoliHouse
    result = filter_items(SAMPLE, Rules(subgroups=["LoliHouse"]))
    assert SAMPLE[3] in result and SAMPLE[1] in result and SAMPLE[0] not in result
    assert reject_reason(SAMPLE[0], Rules(subgroups=["LoliHouse"])) == "字幕组不符"


def test_resolution_filter_accepts_bare_numbers_and_rejects_unknown():
    assert titles(filter_items(SAMPLE, Rules(resolutions=["720p"]))) == [SAMPLE[2].title]
    # 订阅里写 "1080" 或 "1080P" 都等同于 1080p（读取订阅时统一成小写并补 p）
    for written in ("1080", "1080P"):
        rules = Rules.from_subscription({**ROW, "resolution_filter": written})
        assert SAMPLE[0] in filter_items(SAMPLE, rules)
    no_res = item("[G] 某番 - 01", "8" * 40)
    assert reject_reason(no_res, Rules(resolutions=["1080p"])) == "清晰度不符"


def test_include_requires_all_words_exclude_rejects_any():
    rules = Rules(include=["简繁", "1080"])
    assert titles(filter_items(SAMPLE, rules)) == [SAMPLE[1].title, SAMPLE[3].title]
    assert titles(filter_items(SAMPLE, Rules(exclude=["HEVC"]))) == [SAMPLE[0].title]
    assert reject_reason(SAMPLE[1], Rules(exclude=["hevc"])) == "含有排除词“hevc”"


def test_rules_combine():
    rules = Rules(subgroups=["LoliHouse"], resolutions=["1080p"], include=["简繁"], exclude=["720"])
    assert titles(filter_items(SAMPLE, rules)) == [SAMPLE[1].title, SAMPLE[3].title]


ROW = {
    "subgroup_filter": "",
    "resolution_filter": "",
    "include_keywords": "",
    "exclude_keywords": "",
    "season": 1,
}


def test_rules_read_from_subscription_row():
    row = {
        "episode_offset": 28,
        "max_episode": 10,
        "subgroup_filter": "ANi，LoliHouse",
        "resolution_filter": "1080",
        "include_keywords": "简繁 内封",
        "exclude_keywords": "HEVC",
        "season": 2,
    }
    rules = Rules.from_subscription(row)
    assert rules == Rules(["ANi", "LoliHouse"], ["1080p"], ["简繁", "内封"], ["HEVC"], 2, 28, 10)


def pick(items, rules=Rules(), **kwargs):
    kwargs.setdefault("seen_resources", set())
    kwargs.setdefault("seen_episodes", set())
    kwargs.setdefault("first_run", False)
    return select_items(filter_items(items, rules), rules, **kwargs)


def test_select_one_version_per_episode_following_preference_order():
    rules = Rules(subgroups=["LoliHouse", "ANi"], resolutions=["1080p", "720p"])
    selection = pick(SAMPLE, rules)
    # 第 6、7 集各一个；第 7 集有 ANi / LoliHouse 1080p / LoliHouse 720p，应选 LoliHouse 1080p
    assert [i.parsed.episode for i in selection.to_download] == ["06", "07"]
    assert selection.to_download[1].info_hash == "2" * 40


def test_select_skips_seen_resources_and_episodes():
    selection = pick(SAMPLE, seen_episodes={"7"})
    assert [i.parsed.episode for i in selection.to_download] == ["06"]
    selection = pick(SAMPLE, seen_resources={"4" * 40})
    assert [i.parsed.episode for i in selection.to_download] == ["07"]


def test_first_run_downloads_only_latest_episode_and_baselines_the_rest():
    selection = pick(SAMPLE, first_run=True)
    assert [i.parsed.episode for i in selection.to_download] == ["07"]
    assert [i.parsed.episode for i in selection.to_baseline] == ["06"]


def test_download_cap_defers_extra_episodes():
    many = [item(f"[G] 某番 - {n:02d} [1080p]", f"{n:040x}") for n in range(1, 9)]
    selection = pick(many, max_downloads=3)
    assert [i.parsed.episode for i in selection.to_download] == ["01", "02", "03"]
    assert selection.deferred == 5


def test_resource_without_hash_uses_link_as_key():
    no_hash = item("[G] 某番 - 01 [1080p]")
    assert resource_key(no_hash) == no_hash.torrent_url.lower()
    assert pick([no_hash], seen_resources={resource_key(no_hash)}).to_download == []


@pytest.mark.parametrize("episodes", [[], ["05"]])
def test_empty_or_single_input(episodes):
    items = [item(f"[G] 某番 - {e} [1080p]", "9" * 40) for e in episodes]
    selection = pick(items, first_run=True)
    assert len(selection.to_download) == len(episodes)
    assert selection.to_baseline == []


def test_unmarked_later_season_needs_an_episode_offset_but_season_one_accepts_unmarked():
    from app.services.parser import parse_title
    from app.services.sources.base import ResourceItem
    from app.services.subscription_rules import Rules, reject_reason

    def item(title):
        return ResourceItem(title=title, source="mikan", parsed=parse_title(title))

    unmarked = item("[LoliHouse] Show - 38 [1080p]")
    assert reject_reason(unmarked, Rules(season=1)) is None
    assert "没标明第几季" in reject_reason(unmarked, Rules(season=2))
    assert reject_reason(unmarked, Rules(season=2, episode_offset=28)) is None
    # 明确写了别的季度，什么情况下都不收
    assert "季度不符" in reject_reason(item("[G] Show S01E05 [1080p]"), Rules(season=2, episode_offset=28))


def test_default_subgroup_priority_order():
    items = [
        item("[Other] 某番 - 01 [1080p]", "0" * 40),
        item("[北宇治字幕组] 某番 - 01 [1080p]", "1" * 40),
        item("[喵萌奶茶屋] 某番 - 01 [1080p]", "2" * 40),
        item("[ANi] 某番 - 01 [1080p]", "3" * 40),
        item("[桜都字幕组] 某番 - 01 [1080p]", "4" * 40),
        item("[LoliHouse] 某番 - 01 [1080p]", "5" * 40),
    ]
    assert pick(items, Rules()).to_download[0].info_hash == "5" * 40
    assert pick(items[:5], Rules()).to_download[0].info_hash == "4" * 40
    assert pick(items[:4], Rules()).to_download[0].info_hash == "3" * 40
    assert pick(items[:3], Rules()).to_download[0].info_hash == "2" * 40
    assert pick(items[:2], Rules()).to_download[0].info_hash == "1" * 40
    assert pick(items[:1], Rules()).to_download[0].info_hash == "0" * 40
