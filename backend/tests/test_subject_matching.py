"""集数换算、排除同系列别的作品。标题和 Bangumi 数据取自 2026-12-22 的真实结果。"""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers import resources as resources_router
from app.services import subject_matching
from app.services.parser import parse_title
from app.services.sources.base import ResourceItem, ResourceSearchResponse
from app.services.subject_matching import MatchInfo, apply_match, find_other_works

REAL_FETCH = subject_matching._fetch_info

JOJO = [
    {"id": 38326, "name_cn": "JOJO的奇妙冒险", "name": "ジョジョの奇妙な冒険"},
    {"id": 43558, "name_cn": "JOJO的奇妙冒险", "name": "ジョジョの奇妙な冒険"},
    {"id": 85631, "name_cn": "JOJO的奇妙冒险 星尘斗士", "name": "x"},
    {"id": 99859, "name_cn": "JOJO的奇妙冒险 总集篇", "name": "x"},
    {"id": 375913, "name_cn": "JOJO的奇妙冒险 石之海 第2部分", "name": "x"},
    {"id": 551918, "name_cn": "飙马野郎 JOJO的奇妙冒险 第一赛段", "name": "x"},
    {"id": 736529, "name_cn": "飙马野郎 JOJO的奇妙冒险 第四ｰ第六赛段", "name": "x"},
]


def response(*titles: str) -> ResourceSearchResponse:
    return ResourceSearchResponse(items=[
        ResourceItem(source="mikan", title=t, info_hash=f"{n:040d}", magnet=f"magnet:?xt=urn:btih:{n:040d}", parsed=parse_title(t))
        for n, t in enumerate(titles, 1)
    ])


def episodes(result) -> list[str | None]:
    return [i.parsed.episode for i in result.items]


KUSURIYA = MatchInfo(title="药屋少女的呢喃 第三季", base_title="药屋少女的呢喃", season=3, offset=48, total=12)


def test_continuous_and_season_numbers_become_the_same_episode():
    original = response(
        "[绿茶字幕组] 药屋少女的呢喃 第三季 / Kusuriya no Hitorigoto [49][WebRip][1080p][简日内嵌]",
        "[Nix-Raws] 药屋少女的呢喃 第三季 / Kusuriya no Hitorigoto S01E60 [CR WEB-DL 1080p AVC AAC][简繁内封]",
        "[沸班亚马制作组] 药屋少女的呢喃 第三季 - 01 [CR WebRip 1080p H265 AAC][简繁内封字幕]",
        "【豌豆字幕组】[药屋少女的呢喃 / Kusuriya no Hitorigoto S3][12(60)][简体][1080P][MP4]",
        "[某组] 药屋少女的呢喃 - 50 [1080p]",
        "[某组] 药屋少女的呢喃 - 02 [1080p]",  # 没写季度的 02 是第一季的
    )
    result = apply_match(original, KUSURIYA)
    assert episodes(result) == ["01", "12", "01", "12", "02"]
    assert all(i.parsed.season == 3 and i.parsed.season_explicit for i in result.items)
    assert original.items[0].parsed.episode == "49"  # 缓存里的原结果不能被改


def test_manual_offset_and_missing_info_leave_numbers_alone():
    original = response("[绿茶字幕组] 药屋少女的呢喃 第三季 [49][1080p]")
    assert episodes(apply_match(original, KUSURIYA, convert_episodes=False)) == ["49"]
    assert apply_match(original, None) is original


def test_overlapping_numbers_follow_the_subgroup():
    info = MatchInfo(title="某番 第二季", base_title="某番", season=2, offset=12, total=13)
    result = apply_match(response(
        "[甲] 某番 第二季 - 01 [1080p]", "[甲] 某番 第二季 - 13 [1080p]",
        "[乙] 某番 第二季 - 13 [1080p]", "[乙] 某番 第二季 - 25 [1080p]",
    ), info)
    assert episodes(result) == ["01", "13", "01", "13"]


def test_other_works_are_recognised_from_bangumi_titles():
    assert find_other_works(38326, "JOJO的奇妙冒险", JOJO) == ["星尘斗士", "石之海", "飙马野郎"]
    # 飙马野郎自己的页面不能把自己排除掉
    assert find_other_works(551918, "飙马野郎 JOJO的奇妙冒险 第一赛段", JOJO) == []


def test_other_works_are_hidden_including_traditional_titles():
    info = MatchInfo(title="JOJO的奇妙冒险", base_title="JOJO的奇妙冒险", other_works=["飙马野郎"])
    keep = "[某组] JOJO的奇妙冒险 / JoJo's Bizarre Adventure [12][1080p]"
    result = apply_match(response(
        "[悠哈璃羽字幕社&LoliHouse] JOJO的奇妙冒险 飙马野郎 / JoJo's Bizarre Adventure Steel Ball Run - 12 [WebRip 1080p]",
        "【悠哈璃羽字幕社】[JOJO的奇妙冒險 飆馬野郎/JoJo's Bizarre Adventure: Steel Ball Run][12][1080p HEVC][CHT_JP]",
        keep,
    ), info)
    assert [i.title for i in result.items] == [keep]
    assert result.hidden_other_works == 2


@pytest.fixture
def app(tmp_path):
    app = create_app(Settings(_env_file=None, data_dir=tmp_path / "data"))
    with TestClient(app) as client:
        app.state.test_client = client
        yield app


def test_info_is_read_from_bangumi_then_cached(app, monkeypatch):
    monkeypatch.setattr(subject_matching, "_fetch_info", REAL_FETCH)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/v0/episodes":
            return httpx.Response(200, json={"data": [{"sort": 49, "ep": 1}], "total": 12})
        if request.url.path == "/v0/subjects/568244/subjects":
            return httpx.Response(200, json=[{"type": 2, "relation": "前传", "name_cn": "第二季"}])
        return httpx.Response(200, json={"data": []})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return [await subject_matching.get_match_info(app, client, 568244, KUSURIYA.title) for _ in range(2)]

    first, second = asyncio.run(run())
    assert first == second == KUSURIYA
    assert len(calls) == 3


def test_search_route_matches_only_when_a_show_is_given(app, monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return response("[绿茶字幕组] 药屋少女的呢喃 第三季 [49][1080p]")

    async def fake_info(*_args):
        return KUSURIYA

    monkeypatch.setattr(resources_router, "cached_search", fake_search)
    monkeypatch.setattr(resources_router, "get_match_info", fake_info)
    get = app.state.test_client.get
    params = {"q": "药屋少女的呢喃 第三季"}
    assert get("/api/resources/search", params=params).json()["items"][0]["parsed"]["episode"] == "49"
    params |= {"bangumi_id": 568244, "title": KUSURIYA.title}
    assert get("/api/resources/search", params=params).json()["items"][0]["parsed"]["episode"] == "01"


FIRST_SEASON = MatchInfo(title="药屋少女的呢喃", base_title="药屋少女的呢喃", total=24, has_sequel=True)


def test_first_season_does_not_show_later_seasons_continuous_numbers():
    titles = ("[喵萌奶茶屋] 药屋少女的呢喃 [59][1080p]", "[喵萌奶茶屋] 药屋少女的呢喃 [24][1080p]")
    assert episodes(apply_match(response(*titles), FIRST_SEASON)) == ["24"]
    # 没有续作时（还在播的长篇）不能隐藏
    airing = FIRST_SEASON.model_copy(update={"has_sequel": False})
    assert episodes(apply_match(response(*titles), airing)) == ["59", "24"]


def test_mislabelled_number_past_the_last_episode_is_hidden():
    info = MatchInfo(title="飙马野郎 第一赛段", base_title="飙马野郎", total=1, has_sequel=True)
    result = apply_match(response("[甲] 飙马野郎 第一赛段 - 02 [1080p]", "[乙] 飙马野郎 - 02 [1080p]"), info)
    assert result.items == []


SBR = MatchInfo(title="飙马野郎 JOJO的奇妙冒险 第二&第三赛段", base_title="飙马野郎 JOJO的奇妙冒险", offset=1, total=11)


@pytest.mark.parametrize("title, expected", [
    (SBR.title, SBR.base_title),
    ("药屋少女的呢喃 第三季", None),  # “第三季”去掉会混进别的季
    ("药屋少女的呢喃", None),
    ("某番 剧场版", None),
])
def test_wide_keyword_only_drops_unusual_suffixes(title, expected):
    assert subject_matching.wide_keyword(title) == expected


@pytest.mark.parametrize("offset, query, expected", [
    (1, SBR.title, ["08", "01", "11"]),
    (0, SBR.title, ["09"]),  # 没有编号差，分不清是哪一部分的
    (1, "飙马野郎 简体", ["08"]),  # 用户自己换了关键词
])
def test_search_also_finds_releases_without_the_suffix(app, monkeypatch, offset, query, expected):
    async def fake_search(*_args, keyword, **_kwargs):
        full = "[沸班亚马制作组] 飙马野郎 JOJO的奇妙冒险 第二&第三赛段 - 09 [1080p]"
        if keyword != SBR.base_title:
            return response(full)
        return response(
            full,
            "[沸班亚马制作组] 飙马野郎 JOJO的奇妙冒险 第一赛段 - 02 [2160p]",
            "[桜都字幕组] 飙马野郎 JOJO的奇妙冒险 / Steel Ball Run [12][1080P]",
            "[桜都字幕组] 飙马野郎 JOJO的奇妙冒险 / Steel Ball Run [01][1080P]",  # 第一赛段的
        )

    async def fake_info(*_args):
        return SBR.model_copy(update={"offset": offset})

    monkeypatch.setattr(resources_router, "cached_search", fake_search)
    monkeypatch.setattr(resources_router, "get_match_info", fake_info)
    result = app.state.test_client.get("/api/resources/search", params={
        "q": query, "bangumi_id": 639938, "title": SBR.title,
    }).json()
    assert [i["parsed"]["episode"] for i in result["items"]] == expected


def test_older_season_searches_deeper_when_new_season_fills_the_results(app, monkeypatch):
    limits = []

    async def fake_search(*_args, limit, **_kwargs):
        limits.append(limit)
        new = [f"[甲] 药屋少女的呢喃 第三季 [{n}][1080p]" for n in range(49, 59)]
        return response(*new) if limit == 10 else response(*new, "[甲] 药屋少女的呢喃 [03][1080p]")

    async def fake_info(*_args):
        return FIRST_SEASON

    monkeypatch.setattr(resources_router, "cached_search", fake_search)
    monkeypatch.setattr(resources_router, "get_match_info", fake_info)
    items = app.state.test_client.get("/api/resources/search", params={
        "q": "药屋少女的呢喃", "limit": 10, "bangumi_id": 420628, "title": "药屋少女的呢喃",
    }).json()["items"]
    assert limits == [10, resources_router.DEEP_LIMIT]
    assert items[0]["parsed"]["episode"] == "03"


@pytest.mark.parametrize("text, phrase, expected", [
    ("JOJO的奇妙冒險黃金之風", "黄金之风", True),
    ("飆馬野郎", "飙马野郎", True),
    ("JOJO的奇妙冒險 星塵鬥士", "星尘斗士", True),
    ("黄金之国", "黄金之风", False),
    ("黃昏之國", "黄金之风", False),
    ("藥屋少女的呢喃", "亡妃的秘宝", False),
])
def test_traditional_characters_match_simplified(text, phrase, expected):
    assert subject_matching.contains(subject_matching.normalize(text), subject_matching.normalize(phrase)) is expected
