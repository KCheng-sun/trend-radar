"""SMTP 邮件推送（早报默认通道）。"""

import logging
import smtplib
from email.mime.text import MIMEText

from trendradar.config import Settings
from trendradar.notify.base import NotifierError

logger = logging.getLogger(__name__)


class EmailNotifier:
    def __init__(self, settings: Settings):
        self.settings = settings

    def send(self, subject: str, html: str) -> None:
        """发送 HTML 邮件；smtplib 异常立即重试一次，仍失败抛 NotifierError。"""
        msg = MIMEText(html, "html")
        msg["Subject"] = subject
        msg["From"] = self.settings.smtp_from or self.settings.smtp_user
        msg["To"] = self.settings.digest_to

        for attempt in (1, 2):
            try:
                with smtplib.SMTP_SSL(self.settings.smtp_host, self.settings.smtp_port) as smtp:
                    smtp.login(self.settings.smtp_user, self.settings.smtp_pass)
                    smtp.send_message(msg)
                return
            except smtplib.SMTPException as e:
                logger.warning("smtp send failed (attempt %d/2): %s", attempt, e)
        raise NotifierError(f"smtp send failed after retry: {self.settings.smtp_host}")
