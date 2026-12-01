import httpx
import respx

from trendradar.collectors import COLLECTORS

BAIDU_URL = "https://top.baidu.com/api/board?platform=wise&tab=realtime"
ZHIHU_URL = "https://api.zhihu.com/topstory/hot-list?limit=50"
BILI_URL = "https://api.bilibili.com/x/web-interface/search/square?limit=30"

BAIDU_FIXTURE = {
    "success": True,
    "data": {
        "cards": [
            {
                "content": [
                    {"word": "词条一", "hotScore": "456789"},
                    {"word": "词条二", "hotScore": 12345},
                    {"word": "词条三"},
                ]
            }
        ]
    },
}

ZHIHU_FIXTURE = {
    "data": [
        {"target": {"title": "词条一"}, "detail_text": "2345万热度"},
        {"target": {"title": "词条二"}, "detail_text": "热度 678 万"},
        {"target": {"title": "词条三"}, "detail_text": ""},
    ]
}

BILI_FIXTURE = {
    "code": 0,
    "data": {
        "list": [
            {"keyword": "词条一", "position": 1},
            {"keyword": "词条二", "position": 5},
            {"keyword": "词条三"},  # 无 position → 缺省序号+1
        ]
    },
}


@respx.mock
def test_baidu_parses_realtime():
    respx.get(BAIDU_URL).respond(json=BAIDU_FIXTURE)
    entries = COLLECTORS["baidu"](httpx.Client()).collect()
    assert [(e.term, e.rank, e.heat) for e in entries] == [
        ("词条一", 1, 456789),
        ("词条二", 2, 12345),
        ("词条三", 3, None),
    ]
    assert all(e.platform == "baidu" for e in entries)


@respx.mock
def test_baidu_malformed_raises():
    respx.get(BAIDU_URL).respond(json={"data": {"cards": []}})
    try:
        COLLECTORS["baidu"](httpx.Client()).collect()
        raise AssertionError("should raise CollectorError")
    except Exception as e:
        assert type(e).__name__ == "CollectorError"


@respx.mock
def test_zhihu_parses_hot_list():
    respx.get(ZHIHU_URL).respond(json=ZHIHU_FIXTURE)
    entries = COLLECTORS["zhihu"](httpx.Client()).collect()
    assert [(e.term, e.rank, e.heat) for e in entries] == [
        ("词条一", 1, 2345),
        ("词条二", 2, 678),
        ("词条三", 3, None),
    ]
    assert all(e.platform == "zhihu" for e in entries)


@respx.mock
def test_zhihu_malformed_raises():
    respx.get(ZHIHU_URL).respond(json={"data": None})
    try:
        COLLECTORS["zhihu"](httpx.Client()).collect()
        raise AssertionError("should raise CollectorError")
    except Exception as e:
        assert type(e).__name__ == "CollectorError"


@respx.mock
def test_bilibili_parses_square():
    respx.get(BILI_URL).respond(json=BILI_FIXTURE)
    entries = COLLECTORS["bilibili"](httpx.Client()).collect()
    assert [(e.term, e.rank) for e in entries] == [
        ("词条一", 1),
        ("词条二", 5),
        ("词条三", 3),
    ]
    assert all(e.platform == "bilibili" for e in entries)
    assert all(e.heat is None for e in entries)


@respx.mock
def test_bilibili_malformed_raises():
    respx.get(BILI_URL).respond(json={"code": -1})
    try:
        COLLECTORS["bilibili"](httpx.Client()).collect()
        raise AssertionError("should raise CollectorError")
    except Exception as e:
        assert type(e).__name__ == "CollectorError"


def test_registry_contains_cn_sources():
    assert {"baidu", "zhihu", "bilibili"} <= set(COLLECTORS)
