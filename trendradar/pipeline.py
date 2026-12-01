"""流水线编排：一轮采集 → 归并 → 评分 → 详情 → 清理。"""

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from trendradar.ai.llm import LLMClient, LLMDailyLimitExceeded
from trendradar.config import Settings
from trendradar.consensus.details import refresh_event_details
from trendradar.consensus.merger import merge_terms
from trendradar.consensus.scoring import ScoringWeights, compute_score, current_presence
from trendradar.consensus.translate import needs_translation, translate_texts
from trendradar.models import RawEntry
from trendradar.store import (
    add_event_score,
    get_current_terms,
    get_event_terms,
    get_latest_scores,
    kv_delete,
    kv_get,
    kv_set,
    list_active_events,
    list_open_events,
    prune_raw_entries,
    save_dev_items,
    save_raw_entries,
    set_event_status,
    touch_event,
)

if TYPE_CHECKING:
    from trendradar.collectors.base import BaseCollector
    from trendradar.collectors.dev_base import BaseDevCollector

logger = logging.getLogger(__name__)

# 生命周期阈值（计划钉死）：上榜间隔超 2h → cooling；超 3 天 → archived
COOLING_AFTER_HOURS = 2
ARCHIVE_AFTER_DAYS = 3


@dataclass
class CycleReport:
    collected: dict[str, int | None] = field(default_factory=dict)
    merged_new: int = 0
    scored: int = 0
    llm_calls: int = 0


def _llm_day_key() -> str:
    return f"llm_calls_{datetime.now().date()}"


def run_cycle(
    settings: Settings,
    conn: sqlite3.Connection,
    collectors: dict[str, "BaseCollector"] | None = None,
    dev_collectors: dict[str, "BaseDevCollector"] | None = None,
    llm: LLMClient | None = None,
) -> CycleReport:
    """执行一个完整周期。注入参数为 None 时按 settings 自建（生产路径）。"""
    from trendradar.collectors import build_collectors, build_dev_collectors, run_collectors, run_dev_collectors

    if collectors is None:
        collectors = build_collectors(settings)
    if dev_collectors is None:
        dev_collectors = build_dev_collectors(settings)
    if llm is None:
        llm = LLMClient(settings, conn)

    llm_before = int(kv_get(conn, _llm_day_key()) or "0")

    # 1. 采集：单源失败记 None，不阻塞
    raw = run_collectors(collectors)
    dev = run_dev_collectors(dev_collectors)
    for entries in raw.values():
        if entries:
            save_raw_entries(conn, entries)
    for platform, items in dev.items():
        if items:
            save_dev_items(conn, platform, items)

    # 1.5 开发者板块增量翻译（缓存去重；超限只跳过不崩周期）
    dev_texts: list[str] = []
    for items in dev.values():
        if not items:
            continue
        for item in items:
            if item.platform == "github":
                if item.desc and needs_translation(item.desc):
                    dev_texts.append(item.desc)
            elif needs_translation(item.title):
                dev_texts.append(item.title)
    if dev_texts:
        try:
            translate_texts(conn, llm, dev_texts)
        except LLMDailyLimitExceeded:
            logger.warning("llm daily limit reached; dev translation skipped")

    # 2. 新词条：当前榜中未被开放事件（active+cooling）附着的 (term, platform)
    current = get_current_terms(conn)
    attached: set[tuple[str, str]] = set()
    for event in list_open_events(conn):
        attached |= {(t.term, t.platform) for t in get_event_terms(conn, event.event_id)}
    now = datetime.now()
    flat = [
        RawEntry(platform=platform, term=term, rank=rank, heat=None, captured_at=now)
        for platform, terms in current.items()
        for term, rank in terms
    ]
    new_entries = [e for e in flat if (e.term, e.platform) not in attached]
    merge_result = merge_terms(conn, llm, new_entries)

    # 3. 评分：有现势的开放事件；cooling 事件重新上榜 → 复活
    weights = ScoringWeights(
        w_platform=settings.scoring_w_platform,
        w_rank=settings.scoring_w_rank,
        w_velocity=settings.scoring_w_velocity,
    )
    scored = 0
    for event in list_open_events(conn):
        occ = current_presence(get_event_terms(conn, event.event_id), current)
        if not occ:
            continue
        prev_raw = kv_get(conn, f"occ:{event.event_id}")
        prev_occ = (
            [(p, r) for p, r in json.loads(prev_raw)] if prev_raw else None
        )
        score = compute_score(occ, prev_occ, weights)
        add_event_score(conn, event.event_id, score)
        touch_event(conn, event.event_id)
        if event.status == "cooling":
            set_event_status(conn, event.event_id, "active")
        kv_set(conn, f"occ:{event.event_id}", json.dumps(occ))
        scored += 1

    # 4. 生命周期迁移
    for event in list_open_events(conn):
        age = datetime.now() - event.last_seen_at
        if age > timedelta(days=ARCHIVE_AFTER_DAYS):
            set_event_status(conn, event.event_id, "archived")
            kv_delete(conn, f"occ:{event.event_id}")
        elif age > timedelta(hours=COOLING_AFTER_HOURS) and event.status == "active":
            set_event_status(conn, event.event_id, "cooling")

    # 5. 候选池 → AI 补摘要（每日限额超限则跳过）
    active = list_active_events(conn)
    latest = get_latest_scores(conn, [e.event_id for e in active])
    ranked = sorted(
        active,
        key=lambda e: (latest.get(e.event_id) or (0.0, 0.0))[0],
        reverse=True,
    )
    pool = [e.event_id for e in ranked[: settings.candidate_pool_size]]
    try:
        refresh_event_details(conn, llm, pool)
    except LLMDailyLimitExceeded:
        logger.warning("llm daily limit reached; details refresh skipped this cycle")

    # 6. 清理与报告
    prune_raw_entries(conn, settings.raw_retention_days)
    llm_after = int(kv_get(conn, _llm_day_key()) or "0")

    report = CycleReport(
        collected={
            name: (len(entries) if entries is not None else None)
            for name, entries in raw.items()
        },
        merged_new=len(merge_result.new_event_ids),
        scored=scored,
        llm_calls=llm_after - llm_before,
    )
    logger.info("cycle done: %s", report)
    return report
