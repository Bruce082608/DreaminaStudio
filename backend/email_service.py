from __future__ import annotations

import json
import logging
import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from html import escape
from typing import Optional

from tencentcloud.common import credential
from tencentcloud.common.profile.client_profile import ClientProfile
from tencentcloud.common.profile.http_profile import HttpProfile
from tencentcloud.ses.v20201002 import models, ses_client


logger = logging.getLogger("dreamina_backend.email")


class EmailDeliveryError(RuntimeError):
    """Raised when a verification email cannot be accepted by its provider."""


@dataclass(frozen=True)
class EmailDeliveryReceipt:
    provider: str
    message_id: Optional[str] = None
    request_id: Optional[str] = None


@dataclass(frozen=True)
class EmailDeliveryConfig:
    mode: str
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    smtp_from_email: str
    smtp_from_name: str
    smtp_security: str
    smtp_timeout_seconds: float
    ses_secret_id: str
    ses_secret_key: str
    ses_token: str
    ses_region: str
    ses_endpoint: str
    ses_from_email: str
    ses_from_name: str
    ses_reply_to: str
    ses_template_id: int
    ses_template_code_key: str
    ses_template_minutes_key: str
    ses_subject: str
    ses_timeout_seconds: int

    @classmethod
    def from_environment(cls, *, production: bool) -> "EmailDeliveryConfig":
        mode = os.getenv(
            "DREAMINA_EMAIL_DELIVERY_MODE",
            "tencent_ses" if production else "console",
        ).strip().lower()
        if mode == "ses":
            mode = "tencent_ses"
        smtp_security = os.getenv("DREAMINA_SMTP_SECURITY", "ssl").strip().lower()
        try:
            smtp_port = int(os.getenv("DREAMINA_SMTP_PORT", "465"))
            smtp_timeout_seconds = float(os.getenv("DREAMINA_SMTP_TIMEOUT_SECONDS", "15"))
            raw_template_id = os.getenv("DREAMINA_SES_TEMPLATE_ID", "0").strip()
            ses_template_id = int(raw_template_id or "0")
            ses_timeout_seconds = int(os.getenv("DREAMINA_SES_TIMEOUT_SECONDS", "15"))
        except ValueError as error:
            raise EmailDeliveryError("Invalid email delivery numeric configuration") from error

        config = cls(
            mode=mode,
            smtp_host=os.getenv("DREAMINA_SMTP_HOST", "").strip(),
            smtp_port=max(1, min(smtp_port, 65535)),
            smtp_username=os.getenv("DREAMINA_SMTP_USERNAME", "").strip(),
            smtp_password=os.getenv("DREAMINA_SMTP_PASSWORD", ""),
            smtp_from_email=os.getenv("DREAMINA_SMTP_FROM_EMAIL", "").strip(),
            smtp_from_name=os.getenv("DREAMINA_SMTP_FROM_NAME", "Dreamina Studio").strip()
            or "Dreamina Studio",
            smtp_security=smtp_security,
            smtp_timeout_seconds=max(1.0, min(smtp_timeout_seconds, 60.0)),
            ses_secret_id=os.getenv("TENCENTCLOUD_SECRET_ID", "").strip(),
            ses_secret_key=os.getenv("TENCENTCLOUD_SECRET_KEY", ""),
            ses_token=os.getenv("TENCENTCLOUD_TOKEN", "").strip(),
            ses_region=os.getenv("DREAMINA_SES_REGION", "ap-hongkong").strip(),
            ses_endpoint=os.getenv(
                "DREAMINA_SES_ENDPOINT", "ses.tencentcloudapi.com"
            ).strip(),
            ses_from_email=os.getenv("DREAMINA_SES_FROM_EMAIL", "").strip(),
            ses_from_name=os.getenv("DREAMINA_SES_FROM_NAME", "Dreamina Studio").strip()
            or "Dreamina Studio",
            ses_reply_to=os.getenv("DREAMINA_SES_REPLY_TO", "").strip(),
            ses_template_id=ses_template_id,
            ses_template_code_key=os.getenv(
                "DREAMINA_SES_TEMPLATE_CODE_KEY", "code"
            ).strip(),
            ses_template_minutes_key=os.getenv(
                "DREAMINA_SES_TEMPLATE_MINUTES_KEY", "minutes"
            ).strip(),
            ses_subject=os.getenv(
                "DREAMINA_SES_SUBJECT", "Dreamina Studio 注册验证码"
            ).strip(),
            ses_timeout_seconds=max(1, min(ses_timeout_seconds, 60)),
        )
        config.validate(production=production)
        return config

    def validate(self, *, production: bool) -> None:
        if self.mode not in {"tencent_ses", "smtp", "console"}:
            raise EmailDeliveryError(
                "DREAMINA_EMAIL_DELIVERY_MODE must be tencent_ses, smtp, or console"
            )
        if production and self.mode == "console":
            raise EmailDeliveryError("Production email delivery cannot use console mode")
        if self.mode == "console":
            return
        if self.mode == "tencent_ses":
            if not self.ses_secret_id or not self.ses_secret_key:
                raise EmailDeliveryError("Tencent Cloud SES credentials are not configured")
            if self.ses_region not in {"ap-guangzhou", "ap-hongkong"}:
                raise EmailDeliveryError("Tencent Cloud SES region is not supported")
            if not self.ses_endpoint or not self.ses_from_email:
                raise EmailDeliveryError("Tencent Cloud SES sender is not configured")
            if self.ses_template_id <= 0:
                raise EmailDeliveryError("Tencent Cloud SES template ID is not configured")
            if (
                not self.ses_template_code_key
                or not self.ses_template_minutes_key
                or not self.ses_subject
            ):
                raise EmailDeliveryError("Tencent Cloud SES template configuration is incomplete")
            return
        if self.smtp_security not in {"ssl", "starttls"}:
            raise EmailDeliveryError("SMTP security must be ssl or starttls")
        if not self.smtp_host or not self.smtp_from_email:
            raise EmailDeliveryError("SMTP host and sender address must be configured")
        if bool(self.smtp_username) != bool(self.smtp_password):
            raise EmailDeliveryError("SMTP username and password must be configured together")


def _verification_message(
    config: EmailDeliveryConfig,
    *,
    recipient: str,
    code: str,
    expires_minutes: int,
    purpose: str,
) -> EmailMessage:
    action = "重置密码" if purpose == "reset_password" else "注册"
    subject = f"Dreamina Studio {action}验证码"
    safe_code = escape(code)
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr((config.smtp_from_name, config.smtp_from_email))
    message["To"] = recipient
    message["Message-ID"] = make_msgid()
    message.set_content(
        "\n".join(
            [
                f"你的 Dreamina Studio {action}验证码是：{code}",
                f"验证码将在 {expires_minutes} 分钟后失效。",
                "如果不是你本人操作，请忽略这封邮件。",
            ]
        )
    )
    message.add_alternative(
        f"""
        <!doctype html>
        <html lang="zh-CN">
          <body style="margin:0;background:#f4f3eb;color:#171a16;font-family:Arial,'Microsoft YaHei',sans-serif;">
            <div style="max-width:520px;margin:0 auto;padding:40px 20px;">
              <div style="background:#fff;border:1px solid #d7d8cf;border-radius:14px;padding:32px;">
                <div style="font-size:13px;color:#64703d;letter-spacing:.08em;">DREAMINA STUDIO</div>
                <h1 style="margin:12px 0 8px;font-size:22px;">{action}验证码</h1>
                <p style="margin:0;color:#646962;line-height:1.7;">请在网站中输入以下验证码：</p>
                <div style="margin:24px 0;padding:18px 20px;background:#171a16;color:#c7f36a;border-radius:10px;text-align:center;font-size:32px;font-weight:700;letter-spacing:.24em;">{safe_code}</div>
                <p style="margin:0;color:#646962;line-height:1.7;">验证码将在 {expires_minutes} 分钟后失效。如果不是你本人操作，请忽略这封邮件。</p>
              </div>
            </div>
          </body>
        </html>
        """,
        subtype="html",
    )
    return message


def _send_with_tencent_ses(
    config: EmailDeliveryConfig,
    *,
    recipient: str,
    code: str,
    expires_minutes: int,
    purpose: str,
) -> EmailDeliveryReceipt:
    token = config.ses_token or None
    cloud_credential = credential.Credential(
        config.ses_secret_id,
        config.ses_secret_key,
        token,
    )
    http_profile = HttpProfile(
        endpoint=config.ses_endpoint,
        reqTimeout=config.ses_timeout_seconds,
    )
    client_profile = ClientProfile(httpProfile=http_profile)
    client = ses_client.SesClient(cloud_credential, config.ses_region, client_profile)

    template = models.Template()
    template.TemplateID = config.ses_template_id
    template.TemplateData = json.dumps(
        {
            config.ses_template_code_key: code,
            config.ses_template_minutes_key: str(expires_minutes),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )

    request = models.SendEmailRequest()
    sender_name = config.ses_from_name.replace(":", " ").strip()
    request.FromEmailAddress = f"{sender_name} <{config.ses_from_email}>"
    request.Destination = [recipient]
    request.Subject = "Dreamina Studio 重置密码验证码" if purpose == "reset_password" else config.ses_subject
    request.Template = template
    request.TriggerType = 1
    if config.ses_reply_to:
        request.ReplyToAddresses = config.ses_reply_to

    try:
        response = client.SendEmail(request)
    except Exception as error:
        logger.exception(
            "Tencent Cloud SES rejected verification email recipient=%s", recipient
        )
        raise EmailDeliveryError("Tencent Cloud SES delivery failed") from error

    message_id = str(response.MessageId or "").strip()
    request_id = str(response.RequestId or "").strip()
    if not message_id:
        raise EmailDeliveryError("Tencent Cloud SES returned no MessageId")
    return EmailDeliveryReceipt(
        provider="tencent_ses",
        message_id=message_id,
        request_id=request_id or None,
    )


def _send_with_smtp(
    config: EmailDeliveryConfig,
    *,
    recipient: str,
    code: str,
    expires_minutes: int,
    purpose: str,
) -> EmailDeliveryReceipt:
    message = _verification_message(
        config,
        recipient=recipient,
        code=code,
        expires_minutes=expires_minutes,
        purpose=purpose,
    )
    context = ssl.create_default_context()
    try:
        if config.smtp_security == "ssl":
            with smtplib.SMTP_SSL(
                config.smtp_host,
                config.smtp_port,
                timeout=config.smtp_timeout_seconds,
                context=context,
            ) as client:
                if config.smtp_username:
                    client.login(config.smtp_username, config.smtp_password)
                client.send_message(message)
        else:
            with smtplib.SMTP(
                config.smtp_host,
                config.smtp_port,
                timeout=config.smtp_timeout_seconds,
            ) as client:
                client.ehlo()
                client.starttls(context=context)
                client.ehlo()
                if config.smtp_username:
                    client.login(config.smtp_username, config.smtp_password)
                client.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        logger.exception("SMTP verification email delivery failed recipient=%s", recipient)
        raise EmailDeliveryError("SMTP verification email delivery failed") from error
    return EmailDeliveryReceipt(
        provider="smtp",
        message_id=str(message["Message-ID"]),
    )


def send_verification_email(
    *,
    recipient: str,
    code: str,
    expires_minutes: int,
    purpose: str,
    production: bool,
) -> EmailDeliveryReceipt:
    config = EmailDeliveryConfig.from_environment(production=production)
    if config.mode == "console":
        logger.warning(
            "Development verification email recipient=%s purpose=%s code=%s expires_minutes=%s",
            recipient,
            purpose,
            code,
            expires_minutes,
        )
        return EmailDeliveryReceipt(provider="console")
    if config.mode == "tencent_ses":
        return _send_with_tencent_ses(
            config,
            recipient=recipient,
            code=code,
            expires_minutes=expires_minutes,
            purpose=purpose,
        )
    return _send_with_smtp(
        config,
        recipient=recipient,
        code=code,
        expires_minutes=expires_minutes,
        purpose=purpose,
    )
