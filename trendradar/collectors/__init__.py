"""采集器注册表。"""

from trendradar.collectors.base import (
    BaseCollector,
    CollectorError,
    build_collectors,
    run_collectors,
)
from trendradar.collectors.baidu import BaiduCollector
from trendradar.collectors.bilibili import BilibiliCollector
from trendradar.collectors.douyin import DouyinCollector
from trendradar.collectors.weibo import WeiboCollector
from trendradar.collectors.zhihu import ZhihuCollector

COLLECTORS = {
    "weibo": WeiboCollector,
    "baidu": BaiduCollector,
    "zhihu": ZhihuCollector,
    "bilibili": BilibiliCollector,
    "douyin": DouyinCollector,
}
