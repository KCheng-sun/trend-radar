from datetime import datetime

import httpx
import respx

from trendradar.collectors import (
    COLLECTORS,
    CollectorError,
    BaseCollector,
    build_collectors,
    run_collectors,
)
from trendradar.config import Settings
from trendradar.models import RawEntry

WEIBO_URL = (
    "https://m.weibo.cn/api/container/getIndex"
    "?containerid=106003type%3D25%26t%3D3%26filter_type%3Drealtimehot"
)

WEIBO_FIXTURE = {
    "ok": 1,
    "data": {
        "cards": [
            {
                "card_group": [
                    {"desc": "词条一", "desc_extr": 123456, "scheme": "https://m.weibo.cn/search?containerid=xyz"},
                    {"desc": "词条二", "desc_extr": None},
                    {"desc": "词条三"},
                ]
            }
        ]
    },
}


@respx.mock
def test_weibo_parses_realtime_hot():
    respx.get(WEIBO_URL).respond(json=WEIBO_FIXTURE)
    collector = COLLECTORS["weibo"](httpx.Client())
    entries = collector.collect()
    assert [(e.term, e.rank, e.heat) for e in entries] == [
        ("词条一", 1, 123456),
        ("词条二", 2, None),
        ("词条三", 3, None),
    ]
    assert all(e.platform == "weibo" for e in entries)
    assert isinstance(entries[0].captured_at, datetime)
    assert entries[0].url == "https://m.weibo.cn/search?containerid=xyz"
    assert entries[1].url is None  # 无 scheme


@respx.mock
def test_weibo_malformed_raises_collector_error():
    respx.get(WEIBO_URL).respond(json={"unexpected": "shape"})
    collector = COLLECTORS["weibo"](httpx.Client())
    try:
        collector.collect()
        raise AssertionError("should raise CollectorError")
    except CollectorError:
        pass


class _OkCollector(BaseCollector):
    platform = "fakeok"

    def __init__(self):
        super().__init__(httpx.Client())

    def collect(self) -> list[RawEntry]:
        return [RawEntry("fakeok", "词条", 1, None, datetime.now())]


class _FailCollector(BaseCollector):
    platform = "fakefail"

    def __init__(self):
        super().__init__(httpx.Client())

    def collect(self) -> list[RawEntry]:
        raise CollectorError("boom")


def test_run_collectors_isolates_failures():
    result = run_collectors({"fakeok": _OkCollector(), "fakefail": _FailCollector()})
    assert result["fakefail"] is None
    assert result["fakeok"] is not None and len(result["fakeok"]) == 1


class _FlakyCollector(BaseCollector):
    platform = "fakeflaky"

    def __init__(self):
        super().__init__(httpx.Client())
        self.n = 0

    def collect(self) -> list[RawEntry]:
        self.n += 1
        if self.n == 1:
            raise CollectorError("first attempt fails")
        return [RawEntry("fakeflaky", "词条", 1, None, datetime.now())]


def test_run_collectors_retries_once():
    flaky = _FlakyCollector()
    result = run_collectors({"fakeflaky": flaky})
    assert flaky.n == 2
    assert result["fakeflaky"] is not None and len(result["fakeflaky"]) == 1


def test_build_collectors_respects_enabled_sources():
    # 契约：按 enabled_list 与注册表交集构造；未注册的源名被跳过
    settings = Settings(enabled_sources="weibo, notarealsource")
    collectors = build_collectors(settings)
    assert set(collectors) == {"weibo"}


@respx.mock
def test_weibo_visitor_flow_retries_after_redirect():
    """首次调用被 302 到访客系统 → 走 genvisitor/incarnate 换 Cookie → 重试成功。"""
    from trendradar.collectors.weibo import GENVISITOR_URL, INCARNATE_URL

    api_route = respx.get(WEIBO_URL)
    api_route.mock(
        side_effect=[
            httpx.Response(302, headers={"location": "https://visitor.passport.weibo.cn/visitor/visitor?entry=sinawap"}),
            httpx.Response(200, json=WEIBO_FIXTURE),
        ]
    )
    respx.post(GENVISITOR_URL).respond(
        200, text='window.gen_callback && gen_callback({"retcode":20000000,"data":{"tid":"tid123"}});'
    )
    respx.get(INCARNATE_URL, params__contains={"t": "tid123"}).respond(200, json={})

    entries = COLLECTORS["weibo"](httpx.Client()).collect()
    assert entries[0].term == "词条一"
    assert api_route.call_count == 2
