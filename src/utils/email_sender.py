"""Gmail SMTP 邮件发送工具"""
import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587


def _smtp_credentials() -> tuple[str, str]:
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()
    if not user or not password:
        raise RuntimeError("SMTP_USER 或 SMTP_PASSWORD 未配置")
    return user, password


def send_verification_email(to_email: str, token: str) -> None:
    """发送邮箱验证邮件，使用 Gmail SMTP"""
    base_url = os.getenv("FRONTEND_BASE_URL", "").strip().rstrip("/")
    if not base_url:
        raise RuntimeError("FRONTEND_BASE_URL 未配置，无法生成验证链接")

    user, password = _smtp_credentials()
    verify_url = f"{base_url}/verify-email?token={token}"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "验证你的 OpsMind 账号"
    msg["From"] = user
    msg["To"] = to_email

    text = (
        f"请访问以下链接验证你的邮箱（24 小时内有效）：\n\n"
        f"{verify_url}\n\n"
        f"如非本人操作，请忽略此邮件。"
    )
    html = f"""
<div style="font-family:sans-serif;max-width:480px;margin:40px auto;padding:32px;
            border:1px solid #e4e4e7;border-radius:16px;background:#fafafa">
  <h2 style="margin:0 0 16px;font-size:20px;color:#18181b">验证你的 OpsMind 账号</h2>
  <p style="margin:0 0 24px;color:#52525b;line-height:1.7">
    点击下方按钮完成邮箱验证，链接 24 小时内有效。
  </p>
  <a href="{verify_url}"
     style="display:inline-block;padding:12px 24px;border-radius:10px;
            background:#18181b;color:#fff;font-weight:700;text-decoration:none;font-size:15px">
    验证邮箱
  </a>
  <p style="margin:24px 0 0;font-size:13px;color:#71717a">如非本人操作，请忽略此邮件。</p>
</div>
"""

    msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.login(user, password)
        smtp.sendmail(user, to_email, msg.as_string())

    logger.info("验证邮件已发送至 %s", to_email)


def send_verification_code(to_email: str, code: str) -> None:
    """发送6位数字验证码邮件"""
    user, password = _smtp_credentials()

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "OpsMind 注册验证码"
    msg["From"] = user
    msg["To"] = to_email

    text = f"你的 OpsMind 注册验证码是：{code}\n\n验证码 5 分钟内有效，请勿泄露。"
    html = f"""
<div style="font-family:sans-serif;max-width:480px;margin:40px auto;padding:32px;
            border:1px solid #e4e4e7;border-radius:16px;background:#fafafa">
  <h2 style="margin:0 0 16px;font-size:20px;color:#18181b">OpsMind 注册验证码</h2>
  <p style="margin:0 0 24px;color:#52525b;line-height:1.7">你的验证码为（5 分钟内有效）：</p>
  <div style="display:inline-block;padding:16px 32px;border-radius:12px;
              background:#18181b;color:#fff;font-size:32px;font-weight:800;
              letter-spacing:8px">{code}</div>
  <p style="margin:24px 0 0;font-size:13px;color:#71717a">如非本人操作，请忽略此邮件。</p>
</div>
"""
    msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.login(user, password)
        smtp.sendmail(user, to_email, msg.as_string())

    logger.info("验证码邮件已发送至 %s", to_email)
