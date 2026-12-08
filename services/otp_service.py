import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
import requests
from config import Config
from database.db_connection import execute_write, query_one
from services.email_service import is_smtp_configured, send_email
from services.logger import log_app_error


def _hash_otp(channel: str, target: str, otp_code: str) -> str:
    payload = f"{Config.HASH_SALT}:{channel}:{target}:{otp_code.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def is_sms_configured() -> bool:
    provider = (Config.SMS_PROVIDER or "none").strip().lower()
    if provider in ("", "none"):
        return False
    return bool(Config.SMS_API_KEY)


def _send_sms_via_provider(mobile_10_digits: str, message: str):
    provider = (Config.SMS_PROVIDER or "none").strip().lower()
    if provider in ("", "none") or not Config.SMS_API_KEY:
        return False, "SMS provider is not configured."

    to_number = f"+91{mobile_10_digits}"
    try:
        if provider == "twilio" and Config.SMS_ACCOUNT_SID:
            url = f"https://api.twilio.com/2010-04-01/Accounts/{Config.SMS_ACCOUNT_SID}/Messages.json"
            resp = requests.post(
                url,
                auth=(Config.SMS_ACCOUNT_SID, Config.SMS_API_KEY),
                data={"From": Config.SMS_SENDER_ID, "To": to_number, "Body": message},
                timeout=10,
            )
            if 200 <= resp.status_code < 300:
                return True, None
            return False, f"SMS provider returned status {resp.status_code}."

        if provider == "webhook" and Config.SMS_API_URL:
            resp = requests.post(
                Config.SMS_API_URL,
                headers={"Authorization": f"Bearer {Config.SMS_API_KEY}"},
                json={"to": to_number, "sender": Config.SMS_SENDER_ID, "message": message},
                timeout=10,
            )
            if 200 <= resp.status_code < 300:
                return True, None
            return False, f"SMS provider returned status {resp.status_code}."

        return False, "Unsupported or incomplete SMS provider configuration."
    except Exception as exc:
        log_app_error("send_sms_otp", exc)
        return False, "Failed to reach SMS provider."


def send_registration_otp(channel: str, target: str):
    """Generate, hash, store, and dispatch a 6-digit registration OTP."""
    if channel not in ("email", "mobile"):
        return False, "Invalid OTP channel.", 400

    if channel == "email" and not is_smtp_configured():
        return False, "Email SMTP service is not configured.", 503
    if channel == "mobile" and not is_sms_configured():
        return False, "SMS OTP provider is not configured.", 503

    recent = query_one(
        """
        SELECT id, created_at
        FROM registration_otps
        WHERE channel = %s AND target = %s
        ORDER BY id DESC LIMIT 1
        """,
        (channel, target),
    )
    if recent and recent.get("created_at"):
        elapsed = (datetime.now() - recent["created_at"]).total_seconds()
        if elapsed < Config.OTP_RESEND_COOLDOWN_SECONDS:
            wait_s = int(Config.OTP_RESEND_COOLDOWN_SECONDS - elapsed)
            return False, f"Please wait {wait_s} seconds before requesting another OTP.", 429

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    otp_hash = _hash_otp(channel, target, otp_code)
    expires_at = datetime.now() + timedelta(minutes=Config.OTP_EXPIRY_MINUTES)

    # Invalidate prior unconsumed OTPs for this channel+target
    execute_write(
        "UPDATE registration_otps SET consumed_at = NOW() WHERE channel = %s AND target = %s AND consumed_at IS NULL",
        (channel, target),
    )
    execute_write(
        """
        INSERT INTO registration_otps (channel, target, otp_hash, expires_at)
        VALUES (%s, %s, %s, %s)
        """,
        (channel, target, otp_hash, expires_at),
    )

    if channel == "email":
        sent, err = send_email(
            target,
            f"{Config.COLLEGE_CODE} Student Registration Email OTP",
            f"Your {Config.COLLEGE_NAME} registration verification OTP is: {otp_code}\n\n"
            f"This OTP expires in {Config.OTP_EXPIRY_MINUTES} minutes. Do not share it with anyone.",
        )
        if not sent:
            return False, f"Could not send email OTP: {err}", 502
        return True, f"Verification OTP sent to {target}.", 200

    sent, err = _send_sms_via_provider(
        target,
        f"GECM Portal OTP: {otp_code}. Valid for {Config.OTP_EXPIRY_MINUTES} mins.",
    )
    if not sent:
        return False, f"Could not send SMS OTP: {err}", 502
    return True, f"SMS OTP sent to +91{target}.", 200


def verify_registration_otp(channel: str, target: str, submitted_otp: str):
    code = (submitted_otp or "").strip()
    if not code.isdigit() or len(code) != 6:
        return False, "Please enter a valid 6-digit OTP.", 400

    row = query_one(
        """
        SELECT *
        FROM registration_otps
        WHERE channel = %s AND target = %s AND consumed_at IS NULL
        ORDER BY id DESC LIMIT 1
        """,
        (channel, target),
    )
    if not row:
        return False, "No active OTP found. Please request a new OTP.", 400

    if row.get("verified_at") is not None:
        return False, "This OTP has already been verified and cannot be reused.", 400

    if row["expires_at"] < datetime.now():
        return False, "OTP has expired. Please request a new OTP.", 400

    if int(row["attempts"]) >= Config.OTP_MAX_ATTEMPTS:
        return False, "Maximum OTP verification attempts exceeded. Please request a new OTP.", 429

    expected_hash = row["otp_hash"]
    submitted_hash = _hash_otp(channel, target, code)
    if not hmac.compare_digest(expected_hash, submitted_hash):
        execute_write("UPDATE registration_otps SET attempts = attempts + 1 WHERE id = %s", (row["id"],))
        remaining = max(0, Config.OTP_MAX_ATTEMPTS - (int(row["attempts"]) + 1))
        return False, f"Incorrect OTP. {remaining} attempt(s) remaining.", 400

    execute_write("UPDATE registration_otps SET verified_at = NOW() WHERE id = %s", (row["id"],))
    return True, f"{channel.title()} verified successfully.", 200


def is_target_otp_verified(channel: str, target: str) -> bool:
    row = query_one(
        """
        SELECT id
        FROM registration_otps
        WHERE channel = %s AND target = %s
          AND verified_at IS NOT NULL
          AND consumed_at IS NULL
          AND expires_at >= NOW() - INTERVAL 30 MINUTE
        ORDER BY id DESC LIMIT 1
        """,
        (channel, target),
    )
    return row is not None


def consume_target_otp(channel: str, target: str):
    execute_write(
        """
        UPDATE registration_otps
        SET consumed_at = NOW()
        WHERE channel = %s AND target = %s AND verified_at IS NOT NULL AND consumed_at IS NULL
        """,
        (channel, target),
    )
