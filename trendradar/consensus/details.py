"""事件摘要与重要度：对候选池中缺摘要的事件批量调用 LLM 补全。"""

import json
import logging
import sqlite3

from trendradar.ai.llm import LLMClient
from trendradar.store import get_event, get_event_terms, update_event_details

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "你是热点事件编辑。对每个事件，根据其关联的热榜词条，给出："
    "title（不超过20字的事件名）、summary（一句话说清是什么事、影响谁）、"
    "importance（1-5 整数，5 为最重大）。只输出 JSON。"
)


def refresh_event_details(
    conn: sqlite3.Connection,
    llm: LLMClient,
    event_ids: list[int],
) -> None:
    """为缺摘要的事件补 title/summary/importance；幻觉 id 与越界重要度安全处理。"""
    pending = [eid for eid in event_ids if (e := get_event(conn, eid)) and e.summary == ""]
    if not pending:
        return

    payload = {
        "events": [
            {"event_id": eid, "terms": [t.term for t in get_event_terms(conn, eid)]}
            for eid in pending
        ]
    }
    response = llm.chat_json(SYSTEM_PROMPT, json.dumps(payload, ensure_ascii=False))

    requested = set(pending)
    for item in response.get("events", []):
        if not isinstance(item, dict):
            continue
        eid = item.get("event_id")
        if eid not in requested:
            continue  # 幻觉 id 跳过
        title = str(item.get("title") or "")[:20]
        summary = str(item.get("summary") or "")
        try:
            importance = int(item.get("importance") or 1)
        except (ValueError, TypeError):
            importance = 1
        importance = max(1, min(5, importance))
        if not title or not summary:
            continue
        update_event_details(conn, eid, title, summary, importance)
