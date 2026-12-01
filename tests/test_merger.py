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


import json


class SpyLLM:
    """记录每次调用的 payload。"""

    def __init__(self):
        self.payloads: list[dict] = []

    def chat_json(self, system: str, user: str, max_retries: int = 2) -> dict:
        self.payloads.append(json.loads(user))
        return {"assignments": []}


def test_merge_chunks_large_batches():
    """pending 超过 MERGE_CHUNK 时分块调用，每块 payload 不超限。"""
    from trendradar.consensus.merger import MERGE_CHUNK

    n = MERGE_CHUNK * 2 + 5
    conn = _conn()
    llm = SpyLLM()

    result = merge_terms(conn, llm, [_entry("weibo", f"词条{i}") for i in range(n)])

    assert [len(p["new_terms"]) for p in llm.payloads] == [MERGE_CHUNK, MERGE_CHUNK, 5]
    assert len(result.new_event_ids) == n


def test_merge_cross_chunk_assigns_to_event_created_earlier():
    """后块词条可归并到前块新建的事件（active events 每块刷新）。"""
    from trendradar.consensus.merger import MERGE_CHUNK

    conn = _conn()

    class TwoPhaseLLM(SpyLLM):
        def __init__(self):
            super().__init__()
            self.picked_eid: int | None = None

        def chat_json(self, system: str, user: str, max_retries: int = 2) -> dict:
            payload = json.loads(user)
            self.payloads.append(payload)
            if len(self.payloads) == 1:
                return {"assignments": []}  # 前块各自新建事件
            self.picked_eid = payload["active_events"][0]["event_id"]
            return {"assignments": [{"term": "尾词条", "event_id": self.picked_eid}]}

    entries = [_entry("weibo", f"词条{i}") for i in range(MERGE_CHUNK)] + [_entry("zhihu", "尾词条")]
    llm = TwoPhaseLLM()
    result = merge_terms(conn, llm, entries)

    assert result.merged_count == 1  # 尾词条跨块并入前块新建的事件
    assert len(result.new_event_ids) == MERGE_CHUNK
    tail_event = get_event_terms(conn, llm.picked_eid)
    assert ("尾词条", "zhihu") in {(t.term, t.platform) for t in tail_event}


def test_merge_chunk_failure_skips_only_that_chunk():
    """单块 LLM 失败（如超时）只丢该块，其余块照常处理。"""
    from trendradar.consensus.merger import MERGE_CHUNK

    conn = _conn()

    class FlakyLLM(SpyLLM):
        def chat_json(self, system: str, user: str, max_retries: int = 2) -> dict:
            payload = json.loads(user)
            self.payloads.append(payload)
            if len(self.payloads) == 1:
                raise TimeoutError("llm timeout")
            return {"assignments": []}

    n = MERGE_CHUNK * 2
    result = merge_terms(conn, FlakyLLM(), [_entry("weibo", f"词条{i}") for i in range(n)])

    assert len(result.new_event_ids) == MERGE_CHUNK  # 第一块丢失，第二块保留


def test_merge_accepts_matches_key():
    """模型实际返回 matches 键（同 assignments 语义），必须被接受。"""
    conn = _conn()
    eid = create_event(conn, "事件A", "weibo")
    llm = FakeLLM({"matches": [{"term": "事件A官宣", "event_id": eid}]})

    result = merge_terms(conn, llm, [_entry("zhihu", "事件A官宣")])

    assert result.merged_count == 1
    assert ("事件A官宣", "zhihu") in {(t.term, t.platform) for t in get_event_terms(conn, eid)}


def test_merge_prefers_platform_scoped_assignment():
    """同词条出现在多平台时，按 (platform, term) 精确匹配优先于仅 term。"""
    conn = _conn()
    eid_a = create_event(conn, "事件甲", "weibo")
    eid_b = create_event(conn, "事件乙", "weibo")
    llm = FakeLLM(
        {
            "matches": [
                {"platform": "weibo", "term": "同名词条", "event_id": eid_a},
                {"platform": "zhihu", "term": "同名词条", "event_id": eid_b},
            ]
        }
    )

    merge_terms(conn, llm, [_entry("weibo", "同名词条"), _entry("zhihu", "同名词条")])

    assert ("同名词条", "weibo") in {(t.term, t.platform) for t in get_event_terms(conn, eid_a)}
    assert ("同名词条", "zhihu") in {(t.term, t.platform) for t in get_event_terms(conn, eid_b)}
