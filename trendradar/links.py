"""来源平台的外链映射：热榜页与词条搜索页（中文词条需 URL 编码）。"""

from urllib.parse import quote

PLATFORM_BOARD = {
    "weibo": "https://m.weibo.cn/search?containerid=106003type%3D25%26t%3D3%26filter_type%3Drealtimehot",
    "baidu": "https://top.baidu.com/board?platform=wise&tab=realtime",
    "zhihu": "https://www.zhihu.com/hot",
    "bilibili": "https://www.bilibili.com/v/popular/rank/search",
    "douyin": "https://www.douyin.com/hot",
}

PLATFORM_SEARCH = {
    "weibo": "https://s.weibo.cn/weibo?q={q}",
    "baidu": "https://www.baidu.com/s?wd={q}",
    "zhihu": "https://www.zhihu.com/search?q={q}&type=content",
    "bilibili": "https://search.bilibili.com/all?keyword={q}",
    "douyin": "https://www.douyin.com/search/{q}",
}


def board_url(platform: str) -> str | None:
    return PLATFORM_BOARD.get(platform)


def search_url(platform: str, term: str) -> str | None:
    template = PLATFORM_SEARCH.get(platform)
    return template.format(q=quote(term)) if template else None
