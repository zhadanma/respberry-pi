"""一次性验证警报邮件模板（真实SMTP发送，标注为测试）。"""
import sys
import os
import time
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from crea3_monitor.config.settings import load_settings
from crea3_monitor.mail.notifier import MailNotifier, MailConfig

s = load_settings()
notifier = MailNotifier(MailConfig(
    smtp_host=s.smtp_host,
    smtp_port=s.smtp_port,
    sender_email=s.sender_email,
    sender_password=s.sender_password,
    receiver_emails=s.receiver_emails,
))
notifier.send_alert(
    device_id=s.device_id,
    alert_type="fall",
    confidence=0.95,
    message="邮件链路验证（测试邮件，非真实事件）",
    has_clip=False,
)
time.sleep(8)  # 等后台线程完成SMTP
notifier.shutdown()
print("警报邮件提交完成，结果见日志")
