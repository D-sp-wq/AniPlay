"""中文字幕组标题解析测试。"""

import pytest

from app.services.parser import parse_title


@pytest.mark.parametrize(
    ("raw", "subgroup", "episode", "resolution", "codec", "subtitle", "is_collection"),
    [
        (
            "[ANi] 葬送的芙莉莲 / Sousou no Frieren - 28 [1080P][Baha][WEB-DL][AAC AVC][CHT].mp4",
            "ANi",
            "28",
            "1080p",
            "AVC",
            "繁体",
            False,
        ),
        (
            "【喵萌奶茶屋】★10月新番★[孤独摇滚！/Bocchi the Rock!][05][1080p][简日双语][招募翻译]",
            "喵萌奶茶屋",
            "05",
            "1080p",
            None,
            "简日",
            False,
        ),
        (
            "[LoliHouse] 迷宫饭 / Dungeon Meshi - 12v2 [WebRip 1080p HEVC-10bit AAC][简繁内封字幕]",
            "LoliHouse",
            "12v2",
            "1080p",
            "HEVC",
            "简繁",
            False,
        ),
        (
            "[Lilith-Raws] 药屋少女的呢喃 / Kusuriya no Hitorigoto - 01 [Baha][WEB-DL][2160p][4K][AVC AAC][CHT][MKV]",
            "Lilith-Raws",
            "01",
            "2160p",
            "AVC",
            "繁体",
            False,
        ),
        (
            "[桜都字幕组] 败犬女主太多了！ - EP07 [720p][x265][简体内嵌]",
            "桜都字幕组",
            "07",
            "720p",
            "HEVC",
            "简体",
            False,
        ),
        (
            "[NC-Raws] 胆大党 / Dandadan - 03 (CR 1920x1080 AV1 AAC)",
            "NC-Raws",
            "03",
            "1080p",
            "AV1",
            None,
            False,
        ),
        (
            "[MingY] 关于我转生变成史莱姆这档事 第3季 第10话 [1080p][简日内嵌]",
            "MingY",
            "10",
            "1080p",
            None,
            "简日",
            False,
        ),
        (
            "[VGM] 某部番剧合集 全12话 01-12 [1080p][HEVC][简繁]",
            "VGM",
            None,
            "1080p",
            "HEVC",
            "简繁",
            True,
        ),
    ],
)
def test_parse_title_cases(raw, subgroup, episode, resolution, codec, subtitle, is_collection):
    parsed = parse_title(raw)
    assert parsed.subgroup == subgroup
    assert parsed.episode == episode
    assert parsed.resolution == resolution
    assert parsed.codec == codec
    assert parsed.subtitle == subtitle
    assert parsed.is_collection is is_collection
    assert parsed.title


def test_parse_season_variants():
    assert parse_title("[ANi] 某番剧 S02 - 01 [1080p]").season == 2
    assert parse_title("[ANi] 某番剧 第3季 - 01 [1080p]").season == 3
    assert parse_title("[ANi] 某番剧 第二季 - 01 [1080p]").season == 2
    assert parse_title("[ANi] 某番剧 - 01 [1080p]").season == 1


@pytest.mark.parametrize(
    ("raw", "episode", "is_collection"),
    [
        # 番名以数字结尾：“名字 2 - 05”不是 2 到 05 的范围
        ("[G] Mob Psycho 100 - 05 [1080p]", "05", False),
        ("[G] Spy x Family 2 - 05 [1080p]", "05", False),
        ("[G] 86 - 05 [1080p]", "05", False),
        ("[G] 某番 3 - 12 [1080p]", "12", False),
        # 真正的合集
        ("[G] 某番 01-12 [1080p]", None, True),
        ("[G] 某番 [01 - 12 Fin][1080p]", None, True),
        ("[G] 某番 [1-12][1080p]", None, True),
        ("[G] Title EP01-EP12 [1080p]", None, True),
        ("[G] 某番 全12话 [1080p]", None, True),
        # 其他写法的单集
        ("[G] Title S02E05 [1080p]", "05", False),
        ("[G] 某番 [12 END][1080p]", "12", False),
        ("[G] 某番 [12v2][1080p]", "12v2", False),
    ],
)
def test_parse_numeric_titles_and_collections(raw, episode, is_collection):
    parsed = parse_title(raw)
    assert (parsed.episode, parsed.is_collection) == (episode, is_collection)


@pytest.mark.parametrize(
    ("raw", "season"),
    [
        ("[G] Sousou no Frieren 2nd Season - 05 [1080p]", 2),
        ("[G] Title 3rd Season - 05 [1080p]", 3),
        ("[G] 某番 第十二期 - 05 [1080p]", 12),
        ("[G] 某番 第二十季 - 05 [1080p]", 20),
        ("[G] 某番 第二十三季 - 05 [1080p]", 23),
        ("[G] 某番 第十季 - 05 [1080p]", 10),
        ("[G] 某番 第2部 - 05 [1080p]", 2),
        ("[G] 某番 - 05 [1080p]", 1),
    ],
)
def test_parse_more_season_forms(raw, season):
    assert parse_title(raw).season == season


def test_codec_bitdepth_is_not_a_collection_range():
    parsed = parse_title("[Group] Show - 05 [WebRip 1080p x265-10bit AAC][CHS]")
    assert parsed.is_collection is False
    assert parsed.episode == "05"
    assert parse_title("[G] Show - 07 [1080p x264-8bit]").episode == "07"
    assert parse_title("[G] Show [01-12][1080p]").is_collection is True


def test_s02e05_keeps_its_season_and_unmarked_titles_are_not_explicit():
    parsed = parse_title("[G] Show S02E05 [1080p]")
    assert (parsed.season, parsed.season_explicit, parsed.episode) == (2, True, "05")
    plain = parse_title("[G] Show - 05 [1080p]")
    assert (plain.season, plain.season_explicit) == (1, False)
    assert parse_title("Show 第二季 - 03").season_explicit is True


@pytest.mark.parametrize(
    "title",
    ["[Group] Title EP01-12 [1080p]", "Title S01E01-12 1080p WEB-DL", "[G] Title E01-12 1080p", "[G] Title EP01-EP12 [1080p]"],
)
def test_episode_range_batches_are_still_collections(title):
    assert parse_title(title).is_collection is True
