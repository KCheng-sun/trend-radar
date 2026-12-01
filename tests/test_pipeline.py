import json
import sqlite3
from datetime import datetime, timedelta

from trendradar.config import Settings
from trendradar.models import RawEntry
from trendradar.pipeline import run_cycle
from trendradar.store import (
    attach_term,
    create_event,
    get_event_scores,
    get_event_terms,
    get_event,
    init_db,
    list_active_events,
    list_events_by_status,
    kv_get,
    update_event_details,
)


class FakeCollector:
    def __init__(self, platform: str, entries: list[RawEntry] | None):
        self.platform = platform
        self.entries = entries

    def collect(self) -> list[RawEntry]:
        if self.entries is None:
            from trendradar.collectors.base import CollectorError

            raise CollectorError("boom")
        return self.entries


class QueueLLM:
    """按调用次序返回预设响应；响应可为 dict 或 callable(user)->dict。"""

    def __init__(self, responses: list):
        self.responses = list(responses)
        self.calls = 0

    def chat_json(self, system: str, user: str, max_retries: int = 2) -> dict:
        self.calls += 1
        item = self.responses.pop(0)
        return item(user) if callable(item) else item


def _details_response(user: str) -> dict:
    payload = json.loads(user)
    return {
        "events": [
            {"event_id": e["event_id"], "title": "测试事件", "summary": "一句话摘要。", "importance": 4}
            for e in payload["events"]
        ]
    }


def _entry(platform: str, term: str, rank: int) -> RawEntry:
    return RawEntry(platform=platform, term=term, rank=rank, heat=None, captured_at=datetime.now())


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    return conn


def test_full_cycle_merges_cross_platform_event():
    conn = _conn()
    collectors = {
        "fakewb": FakeCollector("fakewb", [_entry("weibo", "某政策", 2)]),
        "fakezh": FakeCollector("fakezh", [_entry("zhihu", "某政策官宣", 1)]),
    }
    llm = QueueLLM(
        [
            # 归并：两条同义新词条 group 1 → 同一事件
            {
                "assignments": [
                    {"term": "某政策", "event_id": None, "group": 1},
                    {"term": "某政策官宣", "event_id": None, "group": 1},
                ]
            },
            _details_response,
        ]
    )

    report = run_cycle(Settings(), conn, collectors=collectors, dev_collectors={}, llm=llm)

    assert report.collected == {"fakewb": 1, "fakezh": 1}
    assert report.merged_new == 1
    assert report.scored == 1

    active = list_active_events(conn)
    assert len(active) == 1
    eid = active[0].event_id
    assert {(t.term, t.platform) for t in get_event_terms(conn, eid)} == {
        ("某政策", "weibo"),
        ("某政策官宣", "zhihu"),
    }
    # score = coverage 10*2 + rank 50*(1/2 + 1/1) = 20 + 75 = 95
    scores = get_event_scores(conn, eid)
    assert len(scores) == 1 and scores[0][1] == 95.0

    # 详情已补全（AI 层第二跳）
    event = get_event(conn, eid)
    assert event.summary == "一句话摘要。"
    assert event.importance == 4
    assert llm.calls == 2

    # kv occ 已记录本周期现势，供下周期算 velocity
    occ = json.loads(kv_get(conn, f"occ:{eid}"))
    assert sorted(map(tuple, occ)) == [("weibo", 2), ("zhihu", 1)]


def test_cycle_continues_when_collector_fails():
    conn = _conn()
    collectors = {
        "failsrc": FakeCollector("failsrc", None),  # 抛 CollectorError
        "oksrc": FakeCollector("oksrc", [_entry("weibo", "词条A", 1)]),
    }
    llm = QueueLLM(
        [
            {"assignments": [{"term": "词条A", "event_id": None}]},
            _details_response,
        ]
    )

    report = run_cycle(Settings(), conn, collectors=collectors, dev_collectors={}, llm=llm)

    assert report.collected["failsrc"] is None
    assert report.collected["oksrc"] == 1
    assert len(list_active_events(conn)) == 1  # 正常源照常产出事件


def test_no_llm_when_nothing_new():
    conn = _conn()
    eid = create_event(conn, "词条A", "weibo")
    update_event_details(conn, eid, "已有标题", "已有摘要", 3)  # 摘要已备 → 无需 AI
    collectors = {"oksrc": FakeCollector("oksrc", [_entry("weibo", "词条A", 1)])}
    llm = QueueLLM([])  # 任何调用都会 IndexError → 测试失败

    report = run_cycle(Settings(), conn, collectors=collectors, dev_collectors={}, llm=llm)

    assert llm.calls == 0
    assert report.llm_calls == 0
    assert report.merged_new == 0
    assert report.scored == 1  # 评分照常（无 LLM）


def test_cooling_and_archive_transitions():
    conn = _conn()
    # 事件一：3 小时未上榜 → cooling
    e1 = create_event(conn, "旧事件一", "weibo")
    # 事件二：4 天未上榜 → archived
    e2 = create_event(conn, "旧事件二", "weibo")
    update_event_details(conn, e1, "t1", "s1", 3)
    update_event_details(conn, e2, "t2", "s2", 3)
    three_hours_ago = (datetime.now() - timedelta(hours=3)).isoformat()
    four_days_ago = (datetime.now() - timedelta(days=4)).isoformat()
    conn.execute("UPDATE events SET last_seen_at = ? WHERE id = ?", (three_hours_ago, e1))
    conn.execute("UPDATE events SET last_seen_at = ? WHERE id = ?", (four_days_ago, e2))
    conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (f"occ:{e2}", "[]"))
    conn.commit()

    # 采集器全部空返回 → 无新词条、无现势命中
    collectors = {"emptysrc": FakeCollector("emptysrc", [])}
    llm = QueueLLM([])

    run_cycle(Settings(), conn, collectors=collectors, dev_collectors={}, llm=llm)

    assert get_event(conn, e1).status == "cooling"
    assert get_event(conn, e2).status == "archived"
    # archived 事件的 kv occ 已清理
    assert kv_get(conn, f"occ:{e2}") is None


def test_cooling_event_revives_when_term_reappears():
    conn = _conn()
    # 第一轮：词条上榜 → 建事件
    collectors = {"src": FakeCollector("src", [_entry("weibo", "词条A", 1)])}
    llm1 = QueueLLM(
        [
            {"assignments": [{"term": "词条A", "event_id": None}]},
            _details_response,
        ]
    )
    run_cycle(Settings(), conn, collectors=collectors, dev_collectors={}, llm=llm1)
    eid = list_active_events(conn)[0].event_id

    # 换榜（词条A掉出）且 last_seen 拔回 3 小时前 → 无现势、超时 → cooling
    collectors2 = {"src": FakeCollector("src", [_entry("weibo", "词条B", 1)])}
    llm2 = QueueLLM(
        [
            {"assignments": [{"term": "词条B", "event_id": None}]},
            _details_response,
        ]
    )
    conn.execute(
        "UPDATE events SET last_seen_at = ? WHERE id = ?",
        ((datetime.now() - timedelta(hours=3)).isoformat(), eid),
    )
    conn.commit()
    run_cycle(Settings(), conn, collectors=collectors2, dev_collectors={}, llm=llm2)
    assert get_event(conn, eid).status == "cooling"

    # 词条A重新上榜：词条已附着 → 不应调 LLM、不应新建重复事件；应复活+重新评分
    collectors3 = {"src": FakeCollector("src", [_entry("weibo", "词条A", 1)])}
    llm3 = QueueLLM([])  # 任何调用都会 IndexError
    run_cycle(Settings(), conn, collectors=collectors3, dev_collectors={}, llm=llm3)

    assert get_event(conn, eid).status == "active"
    a_events = conn.execute(
        "SELECT COUNT(DISTINCT event_id) FROM event_terms WHERE term = ?", ("词条A",)
    ).fetchone()[0]
    assert a_events == 1  # 未创建重复事件
    assert len(get_event_scores(conn, eid)) == 2  # 重新评分
    assert llm3.calls == 0


def test_velocity_uses_previous_cycle_occ():
    conn = _conn()
    # 第一轮：词条 rank 10
    collectors = {
        "src": FakeCollector("src", [_entry("weibo", "词条A", 10)]),
    }
    llm1 = QueueLLM(
        [
            {"assignments": [{"term": "词条A", "event_id": None}]},
            _details_response,
        ]
    )
    run_cycle(Settings(), conn, collectors=collectors, dev_collectors={}, llm=llm1)
    eid = list_active_events(conn)[0].event_id
    first_score = get_event_scores(conn, eid)[-1][1]

    # 第二轮：词条升到 rank 1 → velocity 为正
    collectors2 = {"src": FakeCollector("src", [_entry("weibo", "词条A", 1)])}
    llm2 = QueueLLM([])  # 无新词条、摘要已备
    run_cycle(Settings(), conn, collectors=collectors2, dev_collectors={}, llm=llm2)
    second_score = get_event_scores(conn, eid)[-1][1]

    # 第一轮：10 + 50/10 = 15；第二轮：10 + 50 + (50-5) = 105
    assert first_score == 15.0
    assert second_score == 105.0


class FakeDevCollector:
    def __init__(self, platform: str, items):
        self.platform = platform
        self.items = items

    def collect(self):
        return self.items


def test_cycle_translates_new_dev_items():
    from trendradar.models import DevBoardItem
    from trendradar.store import get_translations

    conn = _conn()
    dev = {
        "hn": FakeDevCollector(
            "hn",
            [
                DevBoardItem("hackernews", "Show HN: Cool Tool", 1, "https://hn", "100 pts"),
                DevBoardItem("github", "user/repo", 2, "https://github.com/user/repo", "12 stars", "A great tool"),
                DevBoardItem("github", "cn/repo", 3, "https://cn", "5 stars", "两小时训出大模型"),  # 中文描述不送翻
            ],
        )
    }
    llm1 = QueueLLM(
        [{"translations": [
            {"orig": "Show HN: Cool Tool", "zh": "Show HN：酷工具"},
            {"orig": "A great tool", "zh": "一个很棒的工具"},
        ]}]
    )
    run_cycle(Settings(), conn, collectors={}, dev_collectors=dev, llm=llm1)

    assert llm1.calls == 1  # 仅一次翻译调用
    assert get_translations(conn, ["Show HN: Cool Tool", "A great tool"]) == {
        "Show HN: Cool Tool": "Show HN：酷工具",
        "A great tool": "一个很棒的工具",
    }

    # 第二轮同板：缓存命中，不再调 LLM
    llm2 = QueueLLM([])
    run_cycle(Settings(), conn, collectors={}, dev_collectors=dev, llm=llm2)
    assert llm2.calls == 0
