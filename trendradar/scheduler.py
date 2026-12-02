"""调度器：周期采集任务与每日早报任务的注册。"""

from typing import Callable

from apscheduler.schedulers.background import BackgroundScheduler

from trendradar.config import Settings


def parse_hhmm(s: str) -> tuple[int, int]:
    """解析 "HH:MM" → (hour, minute)；非法输入抛 ValueError。"""
    try:
        hour_s, minute_s = s.strip().split(":")
        hour, minute = int(hour_s), int(minute_s)
    except (ValueError, AttributeError) as e:
        raise ValueError(f"invalid time format: {s!r}") from e
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"time out of range: {s!r}")
    return hour, minute


def build_scheduler(
    settings: Settings,
    cycle_fn: Callable[[], object],
    digest_fn: Callable[[], object],
) -> BackgroundScheduler:
    """interval 任务：每 collect_interval_min 分钟一轮；cron 任务：digest_time 发早报。"""
    hour, minute = parse_hhmm(settings.digest_time)
    scheduler = BackgroundScheduler(timezone=None)  # 用服务器本地时区
    scheduler.add_job(
        cycle_fn,
        "interval",
        minutes=settings.collect_interval_min,
        id="collect_cycle",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=15 * 60,
    )
    scheduler.add_job(
        digest_fn,
        "cron",
        hour=hour,
        minute=minute,
        id="daily_digest",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3 * 3600,
    )
    return scheduler
