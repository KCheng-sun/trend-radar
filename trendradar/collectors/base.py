"""采集器框架：统一协议、注册表、失败隔离与重试。"""

import logging
from abc import ABC, abstractmethod
from typing import ClassVar

import httpx

from trendradar.config import Settings
from trendradar.models import RawEntry

logger = logging.getLogger(__name__)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class CollectorError(Exception):
    """单个采集源失败（解析错误、网络错误等）。"""


class BaseCollector(ABC):
    """热榜采集器基协议：collect() 失败抛 CollectorError。"""

    platform: ClassVar[str]

    def __init__(self, client: httpx.Client):
        self.client = client

    @abstractmethod
    def collect(self) -> list[RawEntry]:
        raise NotImplementedError


def _attempt(collector: BaseCollector) -> list[RawEntry]:
    """采集一次；失败立即重试一次，再失败抛 CollectorError。"""
    try:
        return collector.collect()
    except CollectorError:
        logger.warning("collector %s failed once, retrying", collector.platform)
        return collector.collect()


def run_collectors(
    collectors: dict[str, BaseCollector],
) -> dict[str, list[RawEntry] | None]:
    """逐源采集：单源失败（含重试）记 None，不阻塞其余源。"""
    result: dict[str, list[RawEntry] | None] = {}
    for name, collector in collectors.items():
        try:
            result[name] = _attempt(collector)
        except Exception:
            logger.warning("collector %s failed after retry, skipped", name, exc_info=True)
            result[name] = None
    return result


def _make_client(settings: Settings) -> httpx.Client:
    if settings.http_proxy:
        return httpx.Client(proxy=settings.http_proxy, headers={"User-Agent": UA}, timeout=15)
    return httpx.Client(headers={"User-Agent": UA}, timeout=15)


def build_collectors(settings: Settings) -> dict[str, BaseCollector]:
    """按 enabled_list 从注册表构造采集器实例。"""
    from trendradar.collectors import COLLECTORS

    client = _make_client(settings)
    return {
        name: COLLECTORS[name](client)
        for name in settings.enabled_list
        if name in COLLECTORS
    }
