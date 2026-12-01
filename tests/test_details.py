import json
import sqlite3

from trendradar.consensus.details import refresh_event_details, reset_open_summaries
from trendradar.store import (
    create_event,
    get_event,
    init_db,
    set_event_status,
    update_event_details,
)


class FakeLLM:
    def __init__(self, response: dict):
        self.response = response
        self.calls = 0

    def chat_json(self, system: str, user: str, max_retries: int = 2) -> dict:
        self.calls += 1
        return self.response


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    return conn


def test_updates_title_summary_importance():
    conn = _conn()
    eid = create_event(conn, "某政策词条", "weibo")
    llm = FakeLLM(
        {
            "events": [
                {
                    "event_id": eid,
                    "title": "某地新政策",
                    "summary": "某地出台住房补贴新政，影响购房家庭。",
                    "importance": 4,
                }
            ]
        }
    )

    refresh_event_details(conn, llm, [eid])

    assert llm.calls == 1
    event = get_event(conn, eid)
    assert event.title == "某地新政策"
    assert event.summary == "某地出台住房补贴新政，影响购房家庭。"
    assert event.importance == 4


def test_importance_clamped():
    conn = _conn()
    e1 = create_event(conn, "词条一", "weibo")
    e2 = create_event(conn, "词条二", "weibo")
    llm = FakeLLM(
        {
            "events": [
                {"event_id": e1, "title": "t1", "summary": "s1", "importance": 9},
                {"event_id": e2, "title": "t2", "summary": "s2", "importance": 0},
            ]
        }
    )

    refresh_event_details(conn, llm, [e1, e2])

    assert get_event(conn, e1).importance == 5  # 9 → clamp 5
    assert get_event(conn, e2).importance == 1  # 0 → clamp 1


def test_unknown_event_id_skipped():
    conn = _conn()
    eid = create_event(conn, "词条一", "weibo")
    llm = FakeLLM(
        {
            "events": [
                {"event_id": 999, "title": "幻觉", "summary": "s", "importance": 3},
                {"event_id": eid, "title": "正常", "summary": "s", "importance": 3},
            ]
        }
    )

    refresh_event_details(conn, llm, [eid])

    event = get_event(conn, eid)
    assert event.title == "正常"
    assert get_event(conn, 999) is None  # 幻觉 id 没有被创建


def test_no_call_when_all_summarized():
    conn = _conn()
    eid = create_event(conn, "词条一", "weibo")
    update_event_details(conn, eid, "已有标题", "已有摘要", 3)
    llm = FakeLLM({"events": []})

    refresh_event_details(conn, llm, [eid])

    assert llm.calls == 0


def test_no_call_when_empty_list():
    conn = _conn()
    llm = FakeLLM({"events": []})
    refresh_event_details(conn, llm, [])
    assert llm.calls == 0


def test_reset_open_summaries():
    conn = _conn()
    e1 = create_event(conn, "词条一", "weibo")
    update_event_details(conn, e1, "t1", "旧摘要一", 3)
    e2 = create_event(conn, "词条二", "weibo")
    update_event_details(conn, e2, "t2", "归档摘要", 3)
    set_event_status(conn, e2, "archived")

    n = reset_open_summaries(conn)

    assert n == 1
    assert get_event(conn, e1).summary == ""  # 开放事件摘要清空待重生成
    assert get_event(conn, e2).summary == "归档摘要"  # archived 不动


def test_details_batched_in_chunks():
    conn = _conn()
    ids = []
    for i in range(17):
        eid = create_event(conn, f"词条{i}", "weibo")
        ids.append(eid)
    response = {
        "events": [
            {"event_id": e, "title": f"t{e}", "summary": "一句话摘要。", "importance": 3}
            for e in ids
        ]
    }
    llm = FakeLLM(response)  # 17 个事件 → 分批 8+8+1 → 3 次调用，每批命中自己的子集

    refresh_event_details(conn, llm, ids)

    assert llm.calls == 3
    assert all(get_event(conn, e).summary == "一句话摘要。" for e in ids)


def test_chunk_failure_skips_only_that_chunk():
    """单块 LLM 超时只丢该块事件，其余块照常补摘要。"""
    from trendradar.consensus.details import DETAILS_CHUNK

    conn = _conn()
    eids = [create_event(conn, f"词条{i}", "weibo") for i in range(DETAILS_CHUNK * 2)]

    class FlakyLLM:
        def __init__(self):
            self.calls = 0

        def chat_json(self, system: str, user: str, max_retries: int = 2) -> dict:
            self.calls += 1
            if self.calls == 1:
                raise TimeoutError("llm timeout")
            return {
                "events": [
                    {"event_id": item["event_id"], "title": f"标题{item['event_id']}", "summary": "摘要内容。", "importance": 2}
                    for item in json.loads(user)["events"]
                ] or []
            }

    refresh_event_details(conn, FlakyLLM(), eids)

    first_chunk = eids[:DETAILS_CHUNK]
    second_chunk = eids[DETAILS_CHUNK:]
    assert all(get_event(conn, eid).summary == "" for eid in first_chunk)  # 第一块丢失
    assert all(get_event(conn, eid).summary == "摘要内容。" for eid in second_chunk)  # 第二块保留

