import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import time
from functools import wraps
from urllib.parse import quote
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from cryptography.fernet import Fernet, InvalidToken
from flask import session, redirect, url_for, flash, request, abort
from werkzeug.security import check_password_hash as werkzeug_check_password_hash
from werkzeug.utils import secure_filename
from config import Config

_ARGON2_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
)

# Centralized RBAC permission matrix (deny by default)
RBAC_PERMISSIONS = {
    "student": {
        "profile:view_own",
        "profile:edit_own",
        "application:submit",
        "application:view_own",
        "application:track_own",
        "certificate:download_own",
        "account:manage_own",
    },
    "hod": {
        "department:view_assigned",
        "application:review_department",
        "application:approve_hod",
        "application:reject_hod",
        "application:forward_principal",
    },
    "principal": {
        "institution:view_hod_approved",
        "application:approve_principal",
        "application:reject_principal",
        "application:return_clarification",
        "application:forward_admin",
        "analytics:view",
    },
    "admin": {
        "student:manage",
        "department:manage",
        "application:process_approved",
        "certificate:generate",
        "certificate:issue",
        "certificate:revoke",
        "analytics:view",
        "backup:manage",
        "audit:view",
    },
}

_DANGEROUS_INNER_EXTS = {
    "php", "phtml", "exe", "bat", "cmd", "sh", "ps1", "js", "vbs",
    "html", "htm", "svg", "jsp", "asp", "aspx", "py", "rb", "pl",
}

_MAGIC_SIGNATURES = {
    "pdf": (b"%PDF-",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
}


def hash_password(password: str) -> str:
    return _ARGON2_HASHER.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    if not stored_hash or not password:
        return False
    if stored_hash.startswith("$argon2"):
        try:
            return _ARGON2_HASHER.verify(stored_hash, password)
        except (VerifyMismatchError, InvalidHashError):
            return False
    return werkzeug_check_password_hash(stored_hash, password)


def needs_password_rehash(stored_hash: str) -> bool:
    if not stored_hash:
        return True
    if not stored_hash.startswith("$argon2"):
        return True
    try:
        return _ARGON2_HASHER.check_needs_rehash(stored_hash)
    except Exception:
        return True


def has_permission(role: str, permission: str) -> bool:
    return permission in RBAC_PERMISSIONS.get((role or "").lower(), set())


def generate_csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


def validate_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        token = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
        expected = session.get("_csrf_token")
        if not expected or not token or not secrets.compare_digest(token, expected):
            abort(403, description="Invalid or missing CSRF token.")


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("auth.login_selector"))
        return f(*args, **kwargs)

    return decorated


def role_required(*allowed_roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in to access this portal.", "warning")
                return redirect(url_for("auth.login_selector"))
            if session.get("role") not in allowed_roles:
                flash("Unauthorized: You do not have permission to access that portal.", "danger")
                return redirect(url_for("auth.redirect_by_role"))
            return f(*args, **kwargs)

        return decorated

    return decorator


def permission_required(permission: str):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in to access this portal.", "warning")
                return redirect(url_for("auth.login_selector"))
            if not has_permission(session.get("role"), permission):
                abort(403, description="Insufficient role permissions.")
            return f(*args, **kwargs)

        return decorated

    return decorator


def allowed_file(filename, allowed_extensions):
    if not filename or "\x00" in filename or "." not in filename:
        return False
    parts = [p.lower() for p in filename.rsplit(".", 2)]
    ext = parts[-1]
    if ext not in allowed_extensions:
        return False
    # Reject double-extension attacks such as payload.php.pdf or script.html.jpg
    if len(parts) == 3 and parts[-2] in _DANGEROUS_INNER_EXTS:
        return False
    return True


def validate_file_magic(file_storage, ext: str) -> bool:
    sigs = _MAGIC_SIGNATURES.get(ext.lower())
    if not sigs:
        return False
    pos = file_storage.stream.tell()
    try:
        header = file_storage.stream.read(16)
    finally:
        file_storage.stream.seek(pos)
    return any(header.startswith(sig) for sig in sigs)


def safe_resolve_path(base_dir: str, rel_path: str):
    """Safely resolve rel_path inside base_dir, returning None on traversal."""
    if not rel_path or "\x00" in rel_path:
        return None
    clean_rel = rel_path.replace("\\", "/").lstrip("/")
    base_real = os.path.realpath(base_dir)
    target_real = os.path.realpath(os.path.join(base_real, clean_rel))
    if target_real == base_real or not target_real.startswith(base_real + os.sep):
        return None
    return target_real


def save_uploaded_file(file_storage, subfolder, allowed_extensions):
    if not file_storage or not file_storage.filename:
        return None, None
    if not allowed_file(file_storage.filename, allowed_extensions):
        return None, f"Invalid file type. Allowed: {', '.join(sorted(allowed_extensions))}"

    safe_name = secure_filename(file_storage.filename)
    if "." not in safe_name:
        return None, "Invalid file name."
    ext = safe_name.rsplit(".", 1)[1].lower()
    if not validate_file_magic(file_storage, ext):
        return None, "Uploaded file content does not match its declared file type."

    unique_name = f"{secrets.token_hex(8)}_{safe_name}"
    target_dir = os.path.join(Config.UPLOAD_FOLDER, subfolder)
    os.makedirs(target_dir, exist_ok=True)
    full_path = os.path.join(target_dir, unique_name)
    file_storage.save(full_path)
    return os.path.join(subfolder, unique_name).replace("\\", "/"), None


def mask_usn(usn):
    if not usn or len(usn) <= 4:
        return "****"
    return f"{usn[:3]}{'*' * (len(usn) - 5)}{usn[-2:]}"


# ---------------------------------------------------------
# Symmetric Encryption & TOTP 2FA Helpers
# ---------------------------------------------------------
def get_fernet(secret_material: str = None) -> Fernet:
    raw = (secret_material or Config.BACKUP_ENCRYPTION_KEY or Config.SECRET_KEY or "dev-key").encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def encrypt_totp_secret(secret_b32: str) -> str:
    return get_fernet(Config.SECRET_KEY).encrypt(secret_b32.encode("utf-8")).decode("ascii")


def decrypt_totp_secret(token_str: str) -> str:
    if not token_str:
        return ""
    try:
        return get_fernet(Config.SECRET_KEY).decrypt(token_str.encode("ascii")).decode("utf-8")
    except InvalidToken:
        return ""


def _totp_at(secret_b32: str, counter: int, digits: int = 6) -> str:
    padded = secret_b32.upper() + "=" * ((8 - len(secret_b32) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10 ** digits)).zfill(digits)


def verify_totp_code(secret_b32: str, code: str, window: int = 1) -> bool:
    if not secret_b32 or not code:
        return False
    cleaned = code.strip().replace(" ", "")
    if not cleaned.isdigit() or len(cleaned) != 6:
        return False
    step = int(time.time() // 30)
    for delta in range(-window, window + 1):
        if hmac.compare_digest(_totp_at(secret_b32, step + delta), cleaned):
            return True
    return False


def get_totp_provisioning_uri(secret_b32: str, account_name: str, issuer: str = "GECM Portal") -> str:
    label = quote(f"{issuer}:{account_name}")
    return f"otpauth://totp/{label}?secret={secret_b32}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


def _hash_recovery_code(code: str) -> str:
    norm = code.strip().upper().replace("-", "")
    return hashlib.sha256(f"{Config.HASH_SALT}:{norm}".encode("utf-8")).hexdigest()


def generate_recovery_codes(count: int = 6):
    codes = [f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}" for _ in range(count)]
    hashes = [_hash_recovery_code(c) for c in codes]
    return codes, json.dumps(hashes)


def verify_and_consume_recovery_code(stored_hashes_json: str, submitted_code: str):
    if not stored_hashes_json or not submitted_code:
        return False, stored_hashes_json
    try:
        hashes = json.loads(stored_hashes_json)
    except Exception:
        return False, stored_hashes_json
    target_hash = _hash_recovery_code(submitted_code)
    for idx, h in enumerate(hashes):
        if hmac.compare_digest(h, target_hash):
            remaining = hashes[:idx] + hashes[idx + 1 :]
            return True, json.dumps(remaining)
    return False, stored_hashes_json
