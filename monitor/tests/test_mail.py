"""邮件模块测试：模板、收件人解析与后台发送队列（不连接真实 SMTP）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crea3_monitor.config.settings import _parse_recipients  # noqa: E402
from crea3_monitor.mail import MailConfig, create_mail_sender  # noqa: E402
from crea3_monitor.mail.sender import MailSender, build_alert, build_report  # noqa: E402

TIMESTAMP = "2026-12-06T12:00:00+08:00"


def make_config() -> MailConfig:
    return MailConfig(
        host="localhost",
        port=25,
        user="",
        auth_code="",
        sender="monitor@example.com",
        recipients=("family@example.com",),
        security="none",
    )


class RecordingSender(MailSender):
    def __init__(self, config: MailConfig) -> None:
        self.sent: list[tuple[str, str]] = []
        super().__init__(config)

    def _send(self, subject: str, body: str) -> None:
        self.sent.append((subject, body))


class MailContentTest(unittest.TestCase):
    def test_alert_content(self) -> None:
        subject, body = build_alert("monitor-01", "fall", 0.88, "检测到疑似跌倒", TIMESTAMP)
        self.assertIn("跌倒", subject)
        self.assertIn("monitor-01", subject)
        self.assertIn("0.88", body)
        self.assertIn("检测到疑似跌倒", body)
        self.assertIn(TIMESTAMP, body)

    def test_unknown_alert_type_uses_raw_value(self) -> None:
        subject, _ = build_alert("monitor-01", "unknown_type", 0.5, "x", TIMESTAMP)
        self.assertIn("unknown_type", subject)

    def test_report_content(self) -> None:
        subject, body = build_report("monitor-01", "normal", "系统运行正常", TIMESTAMP)
        self.assertIn("状态报告", subject)
        self.assertIn("normal", body)
        self.assertIn("系统运行正常", body)

    def test_parse_recipients(self) -> None:
        self.assertEqual(
            _parse_recipients("a@x.com, b@y.com;c@z.com"),
            ("a@x.com", "b@y.com", "c@z.com"),
        )
        self.assertEqual(_parse_recipients(""), ())
        self.assertEqual(_parse_recipients("  "), ())


class MailSenderTest(unittest.TestCase):
    def test_queue_sends_alert_and_report(self) -> None:
        sender = RecordingSender(make_config())
        sender.send_alert("monitor-01", "fall", 0.9, "检测到跌倒", TIMESTAMP)
        sender.send_report("monitor-01", "normal", "系统运行正常", TIMESTAMP)
        sender.close()

        self.assertEqual(len(sender.sent), 2)
        self.assertIn("跌倒", sender.sent[0][0])
        self.assertIn("状态报告", sender.sent[1][0])

    def test_factory_disabled(self) -> None:
        settings = SimpleNamespace(mail_enabled=False)
        self.assertIsNone(create_mail_sender(settings))

    def test_factory_missing_config(self) -> None:
        settings = SimpleNamespace(mail_enabled=True, smtp_host="", mail_to=())
        self.assertIsNone(create_mail_sender(settings))


if __name__ == "__main__":
    unittest.main()
