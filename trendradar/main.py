"""入口：校验配置 → 先跑一轮 → 启动调度 → 起 Web 服务。

用法：python -m trendradar.main
"""

import logging

import uvicorn

from trendradar.config import Settings
from trendradar.jobs import send_digest_job
from trendradar.notify import EmailNotifier
from trendradar.pipeline import run_cycle
from trendradar.scheduler import build_scheduler
from trendradar.store import connect
from trendradar.web.app import create_app

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings.load()
    settings.validate_runtime()

    conn = connect(settings.db_path)

    logger.info("startup: running first collect cycle immediately")
    try:
        report = run_cycle(settings, conn)
        logger.info("startup cycle: %s", report)
    except Exception:
        logger.exception("startup cycle failed (continuing anyway; scheduler will retry)")

    scheduler = build_scheduler(
        settings,
        cycle_fn=lambda: run_cycle(settings, conn),
        digest_fn=lambda: send_digest_job(settings, conn, EmailNotifier(settings)),
    )
    scheduler.start()

    app = create_app(settings, conn)
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")


if __name__ == "__main__":
    main()
