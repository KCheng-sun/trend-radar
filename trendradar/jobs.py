"""定时任务封装：早报推送任务。"""

import logging
import sqlite3
from datetime import datetime

from trendradar.config import Settings
from trendradar.digest.builder import build_digest, render_digest_html
from trendradar.notify.base import Notifier, NotifierError
from trendradar.store import log_push

logger = logging.getLogger(__name__)


def send_digest_job(settings: Settings, conn: sqlite3.Connection, notifier: Notifier) -> bool:
    """构建并发送早报；无内容跳过；发送失败记日志不上抛。成功返回 True。"""
    digest = build_digest(conn)
    if digest is None:
        logger.info("digest job: nothing to send, skipped")
        return False

    date = datetime.now()
    subject = f"热点早报 · {date:%Y-%m-%d}"
    html = render_digest_html(digest, date)
    try:
        notifier.send(subject, html)
    except NotifierError as e:
        logger.error("digest job: send failed: %s", e)
        return False

    log_push(conn, "email", subject, html)
    logger.info("digest job: sent (%d top events)", len(digest.top_events))
    return True
