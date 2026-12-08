import logging
import os
from logging.handlers import RotatingFileHandler
from config import Config

_logger = None


def get_logger():
    global _logger
    if _logger is not None:
        return _logger

    os.makedirs(Config.LOG_FOLDER, exist_ok=True)
    logger = logging.getLogger("gecm_portal")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not logger.handlers:
        fmt = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        )
        file_handler = RotatingFileHandler(
            os.path.join(Config.LOG_FOLDER, "app.log"),
            maxBytes=2 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)

    _logger = logger
    return _logger


def log_auth_failure(role, identifier, ip_addr, reason="invalid_credentials"):
    masked_id = (identifier[:3] + "***") if identifier and len(identifier) > 3 else "***"
    get_logger().warning(
        "AUTH_FAILURE role=%s user=%s ip=%s reason=%s",
        role,
        masked_id,
        ip_addr,
        reason,
    )


def log_security_event(event_type, detail, ip_addr=None):
    get_logger().warning(
        "SECURITY_EVENT type=%s ip=%s detail=%s",
        event_type,
        ip_addr or "-",
        detail,
    )


def log_app_error(context, exc):
    get_logger().error("APP_ERROR context=%s error=%s", context, repr(exc))
