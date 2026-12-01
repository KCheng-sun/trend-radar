import httpx
import respx

from trendradar.collectors import COLLECTORS

DOUYIN_URL = "https://www.douyin.com/aweme/v1/web/hot/search/list/"

DOUYIN_FIXTURE = {
    "status_code": 0,
    "data": {
        "word_list": [
            {"word": "词条一", "hot_value": 9999999, "position": 1},
            {"word": "词条二", "hot_value": 5555555, "position": 7},
            {"word": "词条三"},  # 无 position/hot_value → 缺省
        ]
    },
}


@respx.mock
def test_douyin_parses_hot_search():
    respx.get(DOUYIN_URL).respond(json=DOUYIN_FIXTURE)
    entries = COLLECTORS["douyin"](httpx.Client()).collect()
    assert [(e.term, e.rank, e.heat) for e in entries] == [
        ("词条一", 1, 9999999),
        ("词条二", 7, 5555555),
        ("词条三", 3, None),
    ]
    assert all(e.platform == "douyin" for e in entries)


@respx.mock
def test_douyin_malformed_raises():
    respx.get(DOUYIN_URL).respond(json={"data": {}})
    try:
        COLLECTORS["douyin"](httpx.Client()).collect()
        raise AssertionError("should raise CollectorError")
    except Exception as e:
        assert type(e).__name__ == "CollectorError"


def test_registry_contains_douyin():
    assert "douyin" in COLLECTORS
