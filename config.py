import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-in-production")
    MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
    MYSQL_USER = os.getenv("MYSQL_USER", "root")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
    MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "student_records_db")

    PERMANENT_SESSION_LIFETIME = timedelta(
        minutes=int(os.getenv("SESSION_LIFETIME_MINUTES", "60"))
    )
    IDLE_TIMEOUT_MINUTES = int(os.getenv("IDLE_TIMEOUT_MINUTES", "15"))
    TEMPLATES_AUTO_RELOAD = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
    FORCE_HTTPS = os.getenv("FORCE_HTTPS", "false").lower() == "true"
    ACCOUNT_LOCKOUT_THRESHOLD = int(os.getenv("ACCOUNT_LOCKOUT_THRESHOLD", "5"))
    ACCOUNT_LOCKOUT_MINUTES = int(os.getenv("ACCOUNT_LOCKOUT_MINUTES", "15"))
    BACKUP_ENCRYPTION_KEY = os.getenv("BACKUP_ENCRYPTION_KEY", "")
    REQUIRE_PRIVILEGED_2FA = os.getenv("REQUIRE_PRIVILEGED_2FA", "false").lower() == "true"
    POLICY_VERSION = os.getenv("POLICY_VERSION", "2026.1")
    OTP_EXPIRY_MINUTES = int(os.getenv("OTP_EXPIRY_MINUTES", "10"))
    OTP_RESEND_COOLDOWN_SECONDS = int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "60"))
    OTP_MAX_ATTEMPTS = int(os.getenv("OTP_MAX_ATTEMPTS", "5"))
    MIN_STUDENT_AGE_YEARS = int(os.getenv("MIN_STUDENT_AGE_YEARS", "16"))
    EMAIL_CHECK_MX = os.getenv("EMAIL_CHECK_MX", "true").lower() == "true"

    # Optional SMS Provider (e.g., twilio / msg91 / webhook; leave 'none' if unconfigured)
    SMS_PROVIDER = os.getenv("SMS_PROVIDER", "none")
    SMS_API_URL = os.getenv("SMS_API_URL", "")
    SMS_API_KEY = os.getenv("SMS_API_KEY", "")
    SMS_ACCOUNT_SID = os.getenv("SMS_ACCOUNT_SID", "")
    SMS_SENDER_ID = os.getenv("SMS_SENDER_ID", "")

    UPLOAD_FOLDER = os.path.join(BASE_DIR, os.getenv("UPLOAD_FOLDER", "uploads"))
    GENERATED_DOCUMENTS_FOLDER = os.path.join(
        BASE_DIR, os.getenv("GENERATED_DOCUMENTS_FOLDER", "generated_documents")
    )
    BACKUP_FOLDER = os.path.join(BASE_DIR, os.getenv("BACKUP_FOLDER", "backups"))
    LOG_FOLDER = os.path.join(BASE_DIR, os.getenv("LOG_FOLDER", "logs"))
    BACKUP_RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "14"))
    BACKUP_MAX_FILES = int(os.getenv("BACKUP_MAX_FILES", "20"))
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB upload limit
    ALLOWED_SUPPORTING_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}
    ALLOWED_PHOTO_EXTENSIONS = {"png", "jpg", "jpeg"}
    ALLOWED_PDF_EXTENSIONS = {"pdf"}

    # Email / SMTP Configuration (optional; falls back to in-portal demo link if unset)
    MAIL_SERVER = os.getenv("MAIL_SERVER", "")
    MAIL_PORT = int(os.getenv("MAIL_PORT", "587"))
    MAIL_USE_TLS = os.getenv("MAIL_USE_TLS", "true").lower() == "true"
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER", "gecm22@gmail.com")

    # Rate Limiting
    RATE_LIMIT_ENABLED = os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"
    RATE_LIMIT_AUTH_MAX = int(os.getenv("RATE_LIMIT_AUTH_MAX", "10"))
    RATE_LIMIT_AUTH_WINDOW = int(os.getenv("RATE_LIMIT_AUTH_WINDOW", "300"))
    HASH_SALT = os.getenv("HASH_SALT", "GECM-VTU-TAMPER-PROOF-SALT-2026")

    # GECM Smart Assistant (Google Gemini Free Tier; falls back to KB + live DB responder if unset)
    AI_PROVIDER = os.getenv("AI_PROVIDER", "google")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    AI_TIMEOUT_SECONDS = int(os.getenv("AI_TIMEOUT_SECONDS", "20"))
    AI_RATE_LIMIT_MAX = int(os.getenv("AI_RATE_LIMIT_MAX", "25"))
    AI_RATE_LIMIT_WINDOW = int(os.getenv("AI_RATE_LIMIT_WINDOW", "60"))

    COLLEGE_NAME = os.getenv(
        "COLLEGE_NAME", "Government Engineering College, Mosalehosahalli"
    )
    COLLEGE_CODE = os.getenv("COLLEGE_CODE", "GECM")
    COLLEGE_ADDRESS = os.getenv(
        "COLLEGE_ADDRESS",
        "Doddamallenahalli / Mani Kaval, Mosalehosahalli, Hassan, Karnataka 573212",
    )
    COLLEGE_PHONE = os.getenv("COLLEGE_PHONE", "9448941222")
    COLLEGE_EMAIL = os.getenv("COLLEGE_EMAIL", "gecm22@gmail.com")
    COLLEGE_HOURS = os.getenv("COLLEGE_HOURS", "Monday - Saturday, 9:00 AM - 5:00 PM")
    BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:5000")
