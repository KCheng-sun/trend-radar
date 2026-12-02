import httpx
import respx

from trendradar.collectors import COLLECTORS

DOUYIN_URL = "https://www.douyin.com/aweme/v1/web/hot/search/list/"


def _mock_douyin():
    return respx.get(url__startswith=DOUYIN_URL)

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
    _mock_douyin().respond(json=DOUYIN_FIXTURE)
    entries = COLLECTORS["douyin"](httpx.Client()).collect()
    assert [(e.term, e.rank, e.heat) for e in entries] == [
        ("词条一", 1, 9999999),
        ("词条二", 7, 5555555),
        ("词条三", 3, None),
    ]
    assert all(e.platform == "douyin" for e in entries)


@respx.mock
def test_douyin_malformed_raises():
    _mock_douyin().respond(json={"data": {}})
    try:
        COLLECTORS["douyin"](httpx.Client()).collect()
        raise AssertionError("should raise CollectorError")
    except Exception as e:
        assert type(e).__name__ == "CollectorError"


def test_registry_contains_douyin():
    assert "douyin" in COLLECTORS


@respx.mock
def test_douyin_requests_browser_params_and_referer():
    """真实接口需要浏览器参数与 Referer，否则返回空 body。"""
    route = respx.get(url__startswith="https://www.douyin.com/aweme/v1/web/hot/search/list/")
    route.respond(json=DOUYIN_FIXTURE)
    COLLECTORS["douyin"](httpx.Client()).collect()
    request = route.calls.last.request
    assert "device_platform=webapp" in str(request.url)
    assert request.headers.get("referer") == "https://www.douyin.com/hot"


@respx.mock
def test_douyin_captures_hot_detail_url():
    """热搜词条的官方热点详情页 douyin.com/hot/{sentence_id} 作为原文链接。"""
    fixture = {
        "status_code": 0,
        "data": {
            "word_list": [
                {"word": "词条一", "position": 1, "sentence_id": "2773646"},
                {"word": "词条二", "position": 2},  # 无 sentence_id → None（渲染层兜底搜索页）
            ]
        },
    }
    _mock_douyin().respond(json=fixture)
    entries = COLLECTORS["douyin"](httpx.Client()).collect()
    assert entries[0].url == "https://www.douyin.com/hot/2773646"
    assert entries[1].url is None
