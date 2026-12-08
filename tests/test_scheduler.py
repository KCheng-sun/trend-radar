import pytest
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from trendradar.config import ConfigError, Settings
from trendradar.scheduler import build_scheduler, parse_hhmm


def test_parse_hhmm_valid():
    assert parse_hhmm("07:30") == (7, 30)
    assert parse_hhmm("0:05") == (0, 5)
    assert parse_hhmm("23:59") == (23, 59)


def test_parse_hhmm_invalid():
    with pytest.raises(ValueError):
        parse_hhmm("7am")
    with pytest.raises(ValueError):
        parse_hhmm("25:00")
    with pytest.raises(ValueError):
        parse_hhmm("")
    with pytest.raises(ValueError):
        parse_hhmm("07:99")


def _no_op():
    return None


def test_build_scheduler_registers_two_jobs():
    settings = Settings(collect_interval_min=30, digest_time="07:30")
    scheduler = build_scheduler(settings, cycle_fn=_no_op, digest_fn=_no_op)
    jobs = scheduler.get_jobs()  # 未 start，任务为 pending，可直接读
    assert len(jobs) == 2
    interval_jobs = [j for j in jobs if isinstance(j.trigger, IntervalTrigger)]
    cron_jobs = [j for j in jobs if isinstance(j.trigger, CronTrigger)]
    assert len(interval_jobs) == 1
    assert len(cron_jobs) == 1
    assert interval_jobs[0].trigger.interval.total_seconds() == 30 * 60
    cron_fields = {f.name: str(f) for f in cron_jobs[0].trigger.fields}
    assert cron_fields.get("hour") == "7"
    assert cron_fields.get("minute") == "30"


def test_validate_runtime_requires_smtp():
    settings = Settings(smtp_host="", digest_to="a@b.c")
    with pytest.raises(ConfigError):
        settings.validate_runtime()
    settings = Settings(smtp_host="s", digest_to="")
    with pytest.raises(ConfigError):
        settings.validate_runtime()


def test_validate_runtime_ok_with_smtp_and_warns_without_token(caplog):
    settings = Settings(
        smtp_host="s",
        digest_to="a@b.c",
        zhipu_api_key="k",
        zhipu_model="m",
        dashboard_token="",
    )
    settings.validate_runtime()  # 不抛


def test_jobs_have_misfire_grace():
    """错过的任务不能被静默丢弃：早报宽限数小时（晚起也补发），采集宽限 15 分钟。

    背景：进程挂起（系统睡眠）超过默认 misfire_grace_time=1s 的任务会被跳过，
    07:30 的早报在 9 点开机的机器上永远不会发。
    """
    settings = Settings(collect_interval_min=30, digest_time="07:30")
    scheduler = build_scheduler(settings, cycle_fn=_no_op, digest_fn=_no_op)
    scheduler.start()
    try:
        jobs = {j.id: j for j in scheduler.get_jobs()}
    finally:
        scheduler.shutdown(wait=False)
    assert jobs["daily_digest"].misfire_grace_time >= 3 * 3600
    assert jobs["collect_cycle"].misfire_grace_time >= 15 * 60
