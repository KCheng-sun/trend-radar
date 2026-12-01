import smtplib
import sqlite3
from datetime import datetime

from trendradar.config import Settings
from trendradar.jobs import send_digest_job
from trendradar.models import DevBoardItem
from trendradar.notify.base import Notifier, NotifierError
from trendradar.notify.email_smtp import EmailNotifier
from trendradar.store import init_db, save_dev_items

import trendradar.notify.email_smtp as email_smtp_module


class FakeSMTP:
    behavior: list[str] = []  # 每次 send_message 消费一项："fail" 或 "ok"
    sent: list = []
    inits: list[tuple[str, int]] = []

    def __init__(self, host, port):
        self.host, self.port = host, port
        FakeSMTP.inits.append((host, port))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def login(self, user, password):
        pass

    def send_message(self, msg):
        action = FakeSMTP.behavior.pop(0) if FakeSMTP.behavior else "ok"
        if action == "fail":
            raise smtplib.SMTPException("boom")
        FakeSMTP.sent.append(msg)


def _smtp_settings() -> Settings:
    return Settings(
        smtp_host="smtp.test",
        smtp_port=465,
        smtp_user="user@test",
        smtp_pass="pass",
        smtp_from="from@test",
        digest_to="to@test",
    )


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    return conn


def setup_function():
    FakeSMTP.behavior = []
    FakeSMTP.sent = []
    FakeSMTP.inits = []


def test_send_constructs_message(monkeypatch):
    monkeypatch.setattr(email_smtp_module.smtplib, "SMTP_SSL", FakeSMTP)
    notifier = EmailNotifier(_smtp_settings())

    notifier.send("早报主题", "<p>正文</p>")

    assert len(FakeSMTP.sent) == 1
    msg = FakeSMTP.sent[0]
    assert msg["Subject"] == "早报主题"
    assert msg["From"] == "from@test"
    assert msg["To"] == "to@test"
    payload = msg.get_payload(decode=True).decode("utf-8")
    assert "<p>正文</p>" in payload


def test_send_retries_once(monkeypatch):
    monkeypatch.setattr(email_smtp_module.smtplib, "SMTP_SSL", FakeSMTP)
    FakeSMTP.behavior = ["fail", "ok"]
    notifier = EmailNotifier(_smtp_settings())

    notifier.send("主题", "<p>html</p>")  # 第一次失败，重试成功

    assert len(FakeSMTP.sent) == 1


def test_send_fails_after_retry(monkeypatch):
    monkeypatch.setattr(email_smtp_module.smtplib, "SMTP_SSL", FakeSMTP)
    FakeSMTP.behavior = ["fail", "fail"]
    notifier = EmailNotifier(_smtp_settings())

    try:
        notifier.send("主题", "<p>html</p>")
        raise AssertionError("should raise NotifierError")
    except NotifierError:
        pass
    assert FakeSMTP.sent == []


def test_send_digest_job_skips_when_no_digest(monkeypatch):
    monkeypatch.setattr(email_smtp_module.smtplib, "SMTP_SSL", FakeSMTP)
    conn = _conn()
    notifier = EmailNotifier(_smtp_settings())

    result = send_digest_job(_smtp_settings(), conn, notifier)

    assert result is False
    assert FakeSMTP.sent == []  # 空库不发空邮件


class _ExplodingNotifier:
    def send(self, subject: str, html: str) -> None:
        raise NotifierError("smtp down")


def test_send_digest_job_swallows_notifier_error():
    conn = _conn()
    save_dev_items(
        conn, "github", [DevBoardItem(platform="github", title="u/r", rank=1, url="https://github.com/u/r")]
    )

    result = send_digest_job(_smtp_settings(), conn, _ExplodingNotifier())

    assert result is False  # 不上抛


def test_send_digest_job_logs_push(monkeypatch):
    monkeypatch.setattr(email_smtp_module.smtplib, "SMTP_SSL", FakeSMTP)
    conn = _conn()
    save_dev_items(
        conn, "github", [DevBoardItem(platform="github", title="u/r", rank=1, url="https://github.com/u/r")]
    )
    notifier = EmailNotifier(_smtp_settings())

    result = send_digest_job(_smtp_settings(), conn, notifier)

    assert result is True
    assert len(FakeSMTP.sent) == 1
    rows = conn.execute("SELECT channel, subject FROM push_log").fetchall()
    assert len(rows) == 1 and rows[0][0] == "email"
