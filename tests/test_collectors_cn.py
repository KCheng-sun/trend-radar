import httpx
import respx

from trendradar.collectors import COLLECTORS

BAIDU_URL = "https://top.baidu.com/api/board?platform=pc&tab=realtime"
ZHIHU_URL = "https://api.zhihu.com/topstory/hot-list?limit=50"
BILI_URL = "https://api.bilibili.com/x/web-interface/search/square?limit=30"

BAIDU_FIXTURE = {
    "success": True,
    "data": {
        "cards": [
            {
                "topContent": [
                    {
                        "word": "置顶词条",
                        "hotScore": "7904285",
                        "url": "https://www.baidu.com/s?wd=%E7%BD%AE%E9%A1%B6",
                    }
                ],
                "content": [
                    {"word": "词条一", "hotScore": 456789, "url": "https://www.baidu.com/s?wd=%E8%AF%8D%E6%9D%A1%E4%B8%80"},
                    {"word": "词条二", "hotScore": 12345},
                    {"word": "词条三"},
                ],
            }
        ]
    },
}

ZHIHU_FIXTURE = {
    "data": [
        {"target": {"title": "词条一", "url": "https://api.zhihu.com/questions/123456"}, "detail_text": "2345万热度"},
        {"target": {"title": "词条二"}, "detail_text": "热度 678 万"},
        {"target": {"title": "词条三"}, "detail_text": ""},
    ]
}

BILI_FIXTURE = {
    "code": 0,
    "data": {
        "trending": {
            "list": [
                {"keyword": "词条一", "heat_score": 5000000},
                {"keyword": "词条二", "heat_score": 100},
                {"keyword": "词条三"},  # 无 heat_score
            ]
        }
    },
}


@respx.mock
def test_baidu_parses_realtime():
    respx.get(BAIDU_URL).respond(json=BAIDU_FIXTURE)
    entries = COLLECTORS["baidu"](httpx.Client()).collect()
    assert [(e.term, e.rank, e.heat) for e in entries] == [
        ("置顶词条", 1, 7904285),
        ("词条一", 2, 456789),
        ("词条二", 3, 12345),
        ("词条三", 4, None),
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
    assert [(e.term, e.rank, e.heat) for e in entries] == [
        ("词条一", 1, 5000000),
        ("词条二", 2, 100),
        ("词条三", 3, None),
    ]
    assert all(e.platform == "bilibili" for e in entries)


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


def test_collectors_capture_original_urls():
    import httpx
    import respx as _respx

    @_respx.mock
    def run(platform: str, url: str, fixture: dict):
        _respx.get(url).respond(json=fixture)
        collector = COLLECTORS[platform](httpx.Client())
        return collector.collect()

    baidu = run("baidu", BAIDU_URL, BAIDU_FIXTURE)
    assert baidu[1].url == "https://www.baidu.com/s?wd=%E8%AF%8D%E6%9D%A1%E4%B8%80"
    assert baidu[2].url is None

    zhihu = run("zhihu", ZHIHU_URL, ZHIHU_FIXTURE)
    assert zhihu[0].url == "https://www.zhihu.com/question/123456"  # api 链接转人类页面

    bili = run("bilibili", BILI_URL, BILI_FIXTURE)
    assert bili[0].url is None  # 关键词广场无原始链接
