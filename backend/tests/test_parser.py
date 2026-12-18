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
