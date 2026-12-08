import os
import smtplib
import threading
from email.message import EmailMessage
from config import Config
from services.logger import log_app_error, get_logger


def is_smtp_configured():
    return bool(Config.MAIL_SERVER and Config.MAIL_USERNAME and Config.MAIL_PASSWORD)


def send_email(to_email, subject, body_text, attachment_path=None):
    if not is_smtp_configured():
        get_logger().info("EMAIL_CONSOLE_FALLBACK to=%s subject=%s attachment=%s", to_email, subject, bool(attachment_path))
        return False, "SMTP not configured"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = Config.MAIL_DEFAULT_SENDER or Config.MAIL_USERNAME
    msg["To"] = to_email
    msg.set_content(body_text)

    if attachment_path and os.path.exists(attachment_path):
        with open(attachment_path, "rb") as f:
            data = f.read()
        msg.add_attachment(
            data,
            maintype="application",
            subtype="pdf",
            filename=os.path.basename(attachment_path),
        )

    try:
        with smtplib.SMTP(Config.MAIL_SERVER, Config.MAIL_PORT, timeout=10) as server:
            if Config.MAIL_USE_TLS:
                server.starttls()
            server.login(Config.MAIL_USERNAME, Config.MAIL_PASSWORD)
            server.send_message(msg)
        return True, None
    except Exception as exc:
        log_app_error("send_email", exc)
        return False, str(exc)


def send_email_async(to_email, subject, body_text, attachment_path=None):
    if not to_email:
        return
    t = threading.Thread(
        target=send_email,
        args=(to_email, subject, body_text, attachment_path),
        daemon=True,
    )
    t.start()
