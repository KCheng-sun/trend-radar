"""采集器注册表。"""

from trendradar.collectors.base import (
    BaseCollector,
    CollectorError,
    build_collectors,
    run_collectors,
)
from trendradar.collectors.weibo import WeiboCollector

COLLECTORS = {
    "weibo": WeiboCollector,
}
