"""开发者板块采集器基协议（直出 DevBoardItem，不参与共识）。"""

import logging
from abc import ABC, abstractmethod
from typing import ClassVar

import httpx

from trendradar.config import Settings
from trendradar.models import DevBoardItem

logger = logging.getLogger(__name__)


class BaseDevCollector(ABC):
    platform: ClassVar[str]

    def __init__(self, client: httpx.Client):
        self.client = client

    @abstractmethod
    def collect(self) -> list[DevBoardItem]:
        raise NotImplementedError


def run_dev_collectors(
    collectors: dict[str, BaseDevCollector],
) -> dict[str, list[DevBoardItem] | None]:
    """逐源采集：单源失败记 None，不阻塞其余源（含一次重试）。"""
    from trendradar.collectors.base import CollectorError

    result: dict[str, list[DevBoardItem] | None] = {}
    for name, collector in collectors.items():
        try:
            try:
                result[name] = collector.collect()
            except CollectorError:
                logger.warning("dev collector %s failed once, retrying", name)
                result[name] = collector.collect()
        except Exception:
            logger.warning("dev collector %s failed after retry, skipped", name, exc_info=True)
            result[name] = None
    return result


def build_dev_collectors(settings: Settings) -> dict[str, BaseDevCollector]:
    from trendradar.collectors import DEV_COLLECTORS
    from trendradar.collectors.base import _make_client

    client = _make_client(settings)
    return {
        name: DEV_COLLECTORS[name](client)
        for name in settings.enabled_list
        if name in DEV_COLLECTORS
    }
