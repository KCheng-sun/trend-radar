"""事件归并：新词条经 LLM 判定归属已有事件或新建事件。"""

import json
import logging
import sqlite3

from trendradar.ai.llm import LLMClient, LLMDailyLimitExceeded
from trendradar.models import RawEntry
from trendradar.store import (
    attach_term,
    create_event,
    get_event_terms,
    list_open_events,
    set_event_status,
    touch_event,
)

logger = logging.getLogger(__name__)

MAX_ACTIVE_EVENTS_IN_PROMPT = 30
MERGE_CHUNK = 40  # 每块最多词条数：思考型模型对超大 payload 会超时

SYSTEM_PROMPT = (
    "你是热点事件归并助手。我会给你当前活跃的热点事件（含已关联词条）和新采集的热榜词条。"
    "请判断每个新词条属于哪个已有事件（同一事件在不同平台/不同说法），"
    "没有匹配的 event_id 填 null。"
    "若多个新词条属于同一个向不存在的新事件，给它们填相同的 group 数字（如 1、2）；"
    "独立新词条可不填 group。只输出 JSON，不要输出其他内容。"
)


class MergeResult:
    def __init__(self, new_event_ids: list[int], merged_count: int):
        self.new_event_ids = new_event_ids
        self.merged_count = merged_count

    def __eq__(self, other):
        return (
            isinstance(other, MergeResult)
            and self.new_event_ids == other.new_event_ids
            and self.merged_count == other.merged_count
        )

    def __repr__(self):
        return f"MergeResult(new_event_ids={self.new_event_ids}, merged_count={self.merged_count})"


def _build_prompt_payload(
    active_events: list[tuple[int, list[str]]],
    new_entries: list[RawEntry],
) -> str:
    return json.dumps(
        {
            "active_events": [
                {"event_id": eid, "terms": terms} for eid, terms in active_events
            ],
            "new_terms": [
                {"platform": e.platform, "term": e.term} for e in new_entries
            ],
        },
        ensure_ascii=False,
    )


def merge_terms(
    conn: sqlite3.Connection,
    llm: LLMClient,
    new_entries: list[RawEntry],
) -> MergeResult:
    """把新词条归并到事件：LLM 判定归属；幻觉 id / 未知 term 一律按新建处理。

    大批次分块调用：单块失败（超时等）只丢该块，其余块照常；
    后块可见前块新建的事件（跨块可归并）。"""
    if not new_entries:
        return MergeResult(new_event_ids=[], merged_count=0)

    all_new_ids: list[int] = []
    total_merged = 0
    for start in range(0, len(new_entries), MERGE_CHUNK):
        batch = new_entries[start : start + MERGE_CHUNK]
        try:
            result = _merge_batch(conn, llm, batch)
        except LLMDailyLimitExceeded:
            raise
        except Exception:  # noqa: BLE001
            logger.warning("merge chunk starting at %d failed, skipped", start, exc_info=True)
            continue
        all_new_ids.extend(result.new_event_ids)
        total_merged += result.merged_count
    return MergeResult(new_event_ids=all_new_ids, merged_count=total_merged)


def _merge_batch(
    conn: sqlite3.Connection,
    llm: LLMClient,
    new_entries: list[RawEntry],
) -> MergeResult:
    """单块归并实现：一次 LLM 调用。"""
    if not new_entries:
        return MergeResult(new_event_ids=[], merged_count=0)

    open_events = list_open_events(conn)[:MAX_ACTIVE_EVENTS_IN_PROMPT]
    status_by_id = {e.event_id: e.status for e in open_events}
    active_terms: dict[int, set[tuple[str, str]]] = {}
    active_events_payload: list[tuple[int, list[str]]] = []
    for event in open_events:
        terms = get_event_terms(conn, event.event_id)
        active_terms[event.event_id] = {(t.term, t.platform) for t in terms}
        active_events_payload.append((event.event_id, [t.term for t in terms]))

    # 剔除已附着词条（同 term + 同 platform）——幂等
    pending = [
        e for e in new_entries
        if not any((e.term, e.platform) in terms for terms in active_terms.values())
    ]
    if not pending:
        return MergeResult(new_event_ids=[], merged_count=0)

    user_payload = _build_prompt_payload(active_events_payload, pending)
    response = llm.chat_json(SYSTEM_PROMPT, user_payload)

    valid_event_ids = {eid for eid, _ in active_events_payload}
    pending_terms = {(e.term, e.platform) for e in pending}

    assignment_by_term: dict[str, tuple[int | None, int | None]] = {}
    for item in response.get("assignments", []):
        if not isinstance(item, dict):
            continue
        term = item.get("term")
        event_id = item.get("event_id")
        group = item.get("group")
        if term not in {e.term for e in pending}:
            continue  # 未知 term 的 assignment 丢弃
        if event_id is not None and event_id not in valid_event_ids:
            event_id = None  # 幻觉 id → 新建
        assignment_by_term[term] = (
            event_id,
            int(group) if isinstance(group, int) else None,
        )

    new_event_ids: list[int] = []
    merged_count = 0
    group_to_event: dict[int, int] = {}
    for entry in pending:
        if (entry.term, entry.platform) not in pending_terms:
            continue
        event_id, group = assignment_by_term.get(entry.term, (None, None))
        if event_id is None and group is not None and group in group_to_event:
            event_id = group_to_event[group]  # 同组新词条 → 同一新事件
        if event_id is None:
            created = create_event(conn, entry.term, entry.platform)
            new_event_ids.append(created)
            if group is not None:
                group_to_event[group] = created
        else:
            attach_term(conn, event_id, entry.term, entry.platform)
            touch_event(conn, event_id)
            if status_by_id.get(event_id) == "cooling":
                set_event_status(conn, event_id, "active")  # 新同义词条 → 复活
            merged_count += 1

    logger.info(
        "merge_terms: %d pending, %d merged, %d new",
        len(pending), merged_count, len(new_event_ids),
    )
    return MergeResult(new_event_ids=new_event_ids, merged_count=merged_count)
