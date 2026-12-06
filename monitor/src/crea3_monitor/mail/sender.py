"""SMTP 邮件发送：异常警报与定期状态报告均由监控端直接发出。

凭据只从 .env / 环境变量读取，不写进代码；发送在后台线程进行，
避免 SMTP 超时阻塞视觉检测线程。
"""

from __future__ import annotations

import logging
import queue
import smtplib
import threading
from dataclasses import dataclass
from email.message import EmailMessage

logger = logging.getLogger(__name__)

ALERT_TITLES = {
    "fall": "跌倒",
    "inactivity": "长时间静止",
    "cry": "呼救/尖叫",
    "abnormal_sound": "异常声响",
}


@dataclass(frozen=True)
class MailConfig:
    host: str
    port: int
    user: str
    auth_code: str
    sender: str
    recipients: tuple[str, ...]
    security: str = "ssl"  # ssl / starttls / none
    timeout: float = 10.0


def build_alert(
    device_id: str,
    alert_type: str,
    confidence: float,
    message: str,
    timestamp: str,
) -> tuple[str, str]:
    title = ALERT_TITLES.get(alert_type, alert_type)
    subject = f"[crea3] {title}警报 - {device_id}"
    body = "\n".join(
        [
            f"设备：{device_id}",
            f"时间：{timestamp}",
            f"异常类型：{title}（{alert_type}）",
            f"置信度：{confidence:.2f}",
            f"说明：{message}",
        ]
    )
    return subject, body


def build_report(device_id: str, status: str, message: str, timestamp: str) -> tuple[str, str]:
    subject = f"[crea3] 状态报告 - {device_id}"
    body = "\n".join(
        [
            f"设备：{device_id}",
            f"时间：{timestamp}",
            f"状态：{status}",
            f"说明：{message}",
        ]
    )
    return subject, body


class MailSender:
    def __init__(self, config: MailConfig) -> None:
        self.config = config
        self._queue: queue.Queue[tuple[str, str] | None] = queue.Queue(maxsize=100)
        self._thread = threading.Thread(target=self._worker, name="mail-sender", daemon=True)
        self._thread.start()

    def send_alert(
        self,
        device_id: str,
        alert_type: str,
        confidence: float,
        message: str,
        timestamp: str,
    ) -> None:
        self._enqueue(*build_alert(device_id, alert_type, confidence, message, timestamp))

    def send_report(self, device_id: str, status: str, message: str, timestamp: str) -> None:
        self._enqueue(*build_report(device_id, status, message, timestamp))

    def close(self, timeout: float = 5.0) -> None:
        try:
            self._queue.put(None, timeout=timeout)
        except queue.Full:
            pass
        self._thread.join(timeout=timeout)

    def _enqueue(self, subject: str, body: str) -> None:
        try:
            self._queue.put_nowait((subject, body))
        except queue.Full:
            logger.warning("邮件队列已满，丢弃：%s", subject)

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                subject, body = item
                try:
                    self._send(subject, body)
                    logger.info("邮件已发送：%s", subject)
                except Exception as exc:  # 网络/认证失败不能拖垮监控端
                    logger.error("邮件发送失败（%s）：%s", subject, exc)
            finally:
                self._queue.task_done()

    def _send(self, subject: str, body: str) -> None:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.config.sender
        message["To"] = ", ".join(self.config.recipients)
        message.set_content(body)

        security = self.config.security
        if security == "ssl":
            smtp = smtplib.SMTP_SSL(self.config.host, self.config.port, timeout=self.config.timeout)
        else:
            smtp = smtplib.SMTP(self.config.host, self.config.port, timeout=self.config.timeout)
        with smtp:
            if security == "starttls":
                smtp.starttls()
            if self.config.user:
                smtp.login(self.config.user, self.config.auth_code)
            smtp.send_message(message)
