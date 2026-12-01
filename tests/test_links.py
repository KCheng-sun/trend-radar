from urllib.parse import quote

from trendradar.links import board_url, search_url


def test_board_urls_known():
    assert board_url("weibo").startswith("https://m.weibo.cn/search")
    assert board_url("zhihu") == "https://www.zhihu.com/hot"


def test_search_url_encodes_term():
    url = search_url("zhihu", "词条一")
    assert url == f"https://www.zhihu.com/search?q={quote('词条一')}&type=content"


def test_unknown_platform_returns_none():
    assert search_url("nope", "x") is None
    assert board_url("nope") is None
