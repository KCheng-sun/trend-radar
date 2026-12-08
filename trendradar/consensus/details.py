"""事件摘要与重要度：对候选池中缺摘要的事件批量调用 LLM 补全。"""

import json
import logging
import sqlite3

from trendradar.ai.llm import LLMClient, LLMDailyLimitExceeded
from trendradar.store import get_event, get_event_terms, list_open_events, update_event_details

logger = logging.getLogger(__name__)

DETAILS_CHUNK = 8

SYSTEM_PROMPT = (
    "你是热点事件编辑。对每个事件，根据其关联的热榜词条，给出："
    "title（不超过20字的事件名）、"
    "summary（2-4 句、100-160 字：第一句说清是什么事，"
    "再补充关键背景、进展或争议点，最后点出影响谁或为何值得关注；"
    "只依据词条可推断的信息，不编造细节）、"
    "importance（1-5 整数，5 为最重大）。只输出 JSON。"
)


def reset_open_summaries(conn: sqlite3.Connection) -> int:
    """清空开放事件（active/cooling）的摘要，待下轮或 --refresh 重新生成。"""
    cur = conn.execute(
        "UPDATE events SET summary = '' WHERE status IN ('active','cooling') AND summary != ''"
    )
    conn.commit()
    return cur.rowcount


def refresh_event_details(
    conn: sqlite3.Connection,
    llm: LLMClient,
    event_ids: list[int],
) -> None:
    """为缺摘要的事件补 title/summary/importance；幻觉 id 与越界重要度安全处理。"""
    pending = [eid for eid in event_ids if (e := get_event(conn, eid)) and e.summary == ""]
    if not pending:
        return

    for start in range(0, len(pending), DETAILS_CHUNK):
        chunk = pending[start : start + DETAILS_CHUNK]
        payload = {
            "events": [
                {"event_id": eid, "terms": [t.term for t in get_event_terms(conn, eid)]}
                for eid in chunk
            ]
        }
        try:
            response = llm.chat_json(SYSTEM_PROMPT, json.dumps(payload, ensure_ascii=False))
        except LLMDailyLimitExceeded:
            raise
        except Exception:  # noqa: BLE001
            logger.warning("details chunk starting at %d failed, skipped", start, exc_info=True)
            continue

        requested = set(chunk)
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


if __name__ == "__main__":  # python -m trendradar.consensus.details [--refresh]
    import sys

    from trendradar.config import Settings
    from trendradar.store import connect

    settings = Settings.load()
    if not settings.zhipu_api_key or not settings.zhipu_model:
        raise SystemExit("请在 .env 配置 TRENDRADAR_ZHIPU_API_KEY 与 TRENDRADAR_ZHIPU_MODEL")
    conn = connect(settings.db_path)
    llm = LLMClient(settings, conn)

    if "--refresh" in sys.argv:
        cleared = reset_open_summaries(conn)
        print(f"cleared {cleared} summaries of open events")

    open_ids = [e.event_id for e in list_open_events(conn)]
    refresh_event_details(conn, llm, open_ids)
    print(f"details refreshed for {len(open_ids)} open events")
