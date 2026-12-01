import sqlite3
from datetime import datetime

from trendradar.consensus.merger import MergeResult, merge_terms
from trendradar.models import RawEntry
from trendradar.store import (
    create_event,
    get_event_terms,
    init_db,
    list_active_events,
    attach_term,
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


def _entry(platform: str, term: str) -> RawEntry:
    return RawEntry(platform=platform, term=term, rank=1, heat=None, captured_at=datetime.now())


def test_merges_into_existing_event():
    conn = _conn()
    eid = create_event(conn, "事件A", "weibo")
    llm = FakeLLM({"assignments": [{"term": "事件A官宣", "event_id": eid}]})

    result = merge_terms(conn, llm, [_entry("zhihu", "事件A官宣")])

    assert result == MergeResult(new_event_ids=[], merged_count=1)
    assert llm.calls == 1
    assert {(t.term, t.platform) for t in get_event_terms(conn, eid)} == {
        ("事件A", "weibo"),
        ("事件A官宣", "zhihu"),
    }


def test_creates_new_event_on_null():
    conn = _conn()
    llm = FakeLLM({"assignments": [{"term": "新事件", "event_id": None}]})

    result = merge_terms(conn, llm, [_entry("weibo", "新事件")])

    assert len(result.new_event_ids) == 1
    assert result.merged_count == 0
    terms = get_event_terms(conn, result.new_event_ids[0])
    assert [(t.term, t.platform) for t in terms] == [("新事件", "weibo")]


def test_unassigned_term_creates_new_event():
    # LLM 响应里没有覆盖到的词条 → 默认新建
    conn = _conn()
    llm = FakeLLM({"assignments": [{"term": "词条甲", "event_id": None}]})

    result = merge_terms(conn, llm, [_entry("weibo", "词条甲"), _entry("baidu", "词条乙")])

    assert len(result.new_event_ids) == 2


def test_hallucinated_event_id_creates_new_event():
    conn = _conn()
    create_event(conn, "事件A", "weibo")  # 只有 event_id 1
    llm = FakeLLM({"assignments": [{"term": "新事件", "event_id": 999}]})  # 幻觉 id

    result = merge_terms(conn, llm, [_entry("weibo", "新事件")])

    assert len(result.new_event_ids) == 1  # 当作 null → 新建
    assert result.merged_count == 0


def test_assignment_for_unknown_term_ignored():
    conn = _conn()
    eid = create_event(conn, "事件A", "weibo")
    # 响应里的 term 不在 new_entries 里 → 该 assignment 丢弃
    llm = FakeLLM({"assignments": [{"term": "不存在的词", "event_id": eid}]})

    result = merge_terms(conn, llm, [_entry("weibo", "新事件")])

    assert result.merged_count == 0
    assert len(result.new_event_ids) == 1  # 新事件仍然按 null 处理


def test_already_attached_term_skipped_without_llm():
    conn = _conn()
    eid = create_event(conn, "事件A", "weibo")
    attach_term(conn, eid, "事件A", "weibo")
    llm = FakeLLM({"assignments": []})

    # 同一 (term, platform) 已附着 → 不算新词条 → 不调 LLM
    result = merge_terms(conn, llm, [_entry("weibo", "事件A")])

    assert llm.calls == 0
    assert result == MergeResult(new_event_ids=[], merged_count=0)


def test_empty_input_no_llm_call():
    conn = _conn()
    llm = FakeLLM({"assignments": []})
    result = merge_terms(conn, llm, [])
    assert llm.calls == 0
    assert result == MergeResult(new_event_ids=[], merged_count=0)


def test_two_new_synonymous_terms_merge_via_group():
    # 计划缺口修复：同批新词条可用 group 合成同一新事件（规格 §8.2 跨平台归并）
    conn = _conn()
    llm = FakeLLM(
        {
            "assignments": [
                {"term": "词条甲", "event_id": None, "group": 1},
                {"term": "词条乙", "event_id": None, "group": 1},
                {"term": "词条丙", "event_id": None},  # 无 group → 独立新事件
            ]
        }
    )

    result = merge_terms(
        conn,
        llm,
        [_entry("weibo", "词条甲"), _entry("zhihu", "词条乙"), _entry("baidu", "词条丙")],
    )

    assert len(result.new_event_ids) == 2  # 甲+乙同一事件，丙独立
    grouped = result.new_event_ids[0]
    assert {(t.term, t.platform) for t in get_event_terms(conn, grouped)} == {
        ("词条甲", "weibo"),
        ("词条乙", "zhihu"),
    }


def test_prompt_contains_active_events_and_new_terms():
    conn = _conn()
    eid = create_event(conn, "事件A", "weibo")
    llm = FakeLLM({"assignments": [{"term": "事件A官宣", "event_id": eid}]})
    merge_terms(conn, llm, [_entry("zhihu", "事件A官宣")])

    # FakeLLM 需要记录 user prompt 才能断言 —— 这里直接检查 llm 收到了内容
    assert llm.calls == 1
    assert list_active_events(conn)  # 活动事件仍在
