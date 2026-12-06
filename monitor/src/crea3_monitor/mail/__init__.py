"""邮件模块：SMTP 发送异常警报与定期状态报告。

邮件均由监控端直接发出，不经过 PC。
"""

from __future__ import annotations

import logging

from .sender import MailConfig, MailSender

logger = logging.getLogger(__name__)


def create_mail_sender(settings) -> MailSender | None:
    if not settings.mail_enabled:
        logger.info("邮件未启用（MAIL_ENABLED=false）")
        return None
    if not settings.smtp_host or not settings.mail_to:
        logger.warning("邮件已启用但 SMTP_HOST / MAIL_TO 未配置，邮件功能停用")
        return None
    sender = settings.smtp_from or settings.smtp_user
    if not sender:
        logger.warning("邮件已启用但发件人（SMTP_FROM / SMTP_USER）为空，邮件功能停用")
        return None

    config = MailConfig(
        host=settings.smtp_host,
        port=settings.smtp_port,
        user=settings.smtp_user,
        auth_code=settings.smtp_auth_code,
        sender=sender,
        recipients=settings.mail_to,
        security=settings.smtp_security,
        timeout=settings.mail_timeout_seconds,
    )
    logger.info("邮件已启用：%s:%s → %s", config.host, config.port, ", ".join(config.recipients))
    return MailSender(config)


__all__ = ["MailConfig", "MailSender", "create_mail_sender"]
