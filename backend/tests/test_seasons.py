"""往季番剧接口测试。用假的 Bangumi 代替真实网络请求。"""

import json
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services.seasons import season_range
from tests.test_calendar import make_app, timeout

PAGE = {
    "total": 45,
    "data": [
        {
            "id": 1,
            "name": "負けヒロイン",
            "name_cn": "败犬女主太多了！",
            "date": "2024-07-13",
            "rating": {"score": 8.0, "rank": 100},
            "collection": {"doing": 7428, "collect": 47487},
        },
        {"name": "缺少 id 的坏数据"},
    ],
}
URL = "/api/calendar/season?year=2024&month=7"


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=PAGE)


@pytest.mark.parametrize(
    ("year", "month", "start", "end"),
    [
        (2024, 7, date(2024, 6, 20), date(2024, 9, 20)),
        (2024, 10, date(2024, 9, 20), date(2024, 12, 20)),
        (2025, 1, date(2024, 12, 20), date(2025, 3, 20)),  # 1 月季从去年 12 月下旬算起
    ],
)
def test_season_range(year, month, start, end):
    assert season_range(year, month) == (start, end)


def test_season_queries_bangumi_then_uses_cache(tmp_path, monkeypatch):
    app, _, calls = make_app(tmp_path, monkeypatch, ok)
    with TestClient(app) as client:
        first = client.get(URL)
        second = client.get(URL)

    assert first.status_code == 200
    body = first.json()
    assert body["total"] == 45 and body["stale"] is False
    assert [item["id"] for item in body["items"]] == [1]
    assert body["items"][0]["collected"] == 47487
    assert second.json() == body
    assert len(calls) == 1
    assert json.loads(calls[0].content) == {
        "keyword": "",
        "sort": "heat",
        "filter": {"type": [2], "air_date": [">=2024-06-20", "<2024-09-20"]},
    }


def test_season_sort_kind_and_page_are_separate(tmp_path, monkeypatch):
    app, _, calls = make_app(tmp_path, monkeypatch, ok)
    with TestClient(app) as client:
        for extra in ("", "&sort=score", "&kind=movie", "&offset=20"):
            assert client.get(URL + extra).status_code == 200

    assert len(calls) == 4
    assert json.loads(calls[1].content)["sort"] == "score"
    assert json.loads(calls[2].content)["filter"]["meta_tags"] == ["剧场版"]
    assert calls[3].url.params["offset"] == "20"


def test_season_failure_returns_old_cache_or_502(tmp_path, monkeypatch):
    broken = {"on": False}
    app, _, _ = make_app(
        tmp_path, monkeypatch, lambda req: timeout(req) if broken["on"] else ok(req)
    )
    with TestClient(app) as client:
        client.get(URL)
        broken["on"] = True
        old = client.get(URL + "&refresh=true")
        missing = client.get("/api/calendar/season?year=2020&month=1")

    assert old.status_code == 200 and old.json()["stale"] is True
    assert missing.status_code == 502


@pytest.mark.parametrize(
    "query",
    ["year=2024&month=5", "year=1900&month=1", "month=1", "year=2024&month=7&sort=x", "year=2024&month=7&kind=x"],
)
def test_season_rejects_bad_params(tmp_path, monkeypatch, query):
    app, _, calls = make_app(tmp_path, monkeypatch, ok)
    with TestClient(app) as client:
        assert client.get(f"/api/calendar/season?{query}").status_code == 422
    assert not calls
