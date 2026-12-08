import time
from collections import defaultdict, deque
from functools import wraps
from threading import Lock
from flask import request, render_template
from config import Config
from services.logger import log_security_event

_buckets = defaultdict(deque)
_lock = Lock()


def reset_rate_limits():
    with _lock:
        _buckets.clear()


def _client_key(scope):
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "127.0.0.1").split(",")[0].strip()
    return f"{scope}:{ip}"


def rate_limit(max_requests=None, window_seconds=None, scope="default", methods=("POST",)):
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if not Config.RATE_LIMIT_ENABLED or (methods and request.method not in methods):
                return f(*args, **kwargs)
            limit = max_requests or Config.RATE_LIMIT_AUTH_MAX
            window = window_seconds or Config.RATE_LIMIT_AUTH_WINDOW
            now = time.monotonic()
            key = _client_key(scope)

            with _lock:
                q = _buckets[key]
                while q and (now - q[0]) > window:
                    q.popleft()
                if len(q) >= limit:
                    log_security_event("rate_limit_exceeded", f"scope={scope}", request.remote_addr)
                    return (
                        render_template(
                            "errors/error.html",
                            code=429,
                            title="Too Many Requests",
                            message=f"Rate limit exceeded for this action. Please wait {window} seconds and try again.",
                        ),
                        429,
                    )
                q.append(now)
            return f(*args, **kwargs)

        return wrapped

    return decorator
