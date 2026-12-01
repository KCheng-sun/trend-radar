"""采集器注册表。"""

from trendradar.collectors.base import (
    BaseCollector,
    CollectorError,
    build_collectors,
    run_collectors,
)
from trendradar.collectors.baidu import BaiduCollector
from trendradar.collectors.bilibili import BilibiliCollector
from trendradar.collectors.dev_base import BaseDevCollector, build_dev_collectors, run_dev_collectors
from trendradar.collectors.douyin import DouyinCollector
from trendradar.collectors.github import GithubTrendingCollector
from trendradar.collectors.hackernews import HackerNewsCollector
from trendradar.collectors.v2ex import V2exCollector
from trendradar.collectors.weibo import WeiboCollector
from trendradar.collectors.zhihu import ZhihuCollector

COLLECTORS = {
    "weibo": WeiboCollector,
    "baidu": BaiduCollector,
    "zhihu": ZhihuCollector,
    "bilibili": BilibiliCollector,
    "douyin": DouyinCollector,
}

DEV_COLLECTORS = {
    "github": GithubTrendingCollector,
    "hackernews": HackerNewsCollector,
    "v2ex": V2exCollector,
}
