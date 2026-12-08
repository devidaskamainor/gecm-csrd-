import io
import os
import time
import pytest

from app import create_app
from config import Config
from database.db_connection import get_db_connection, query_one, execute_write
from database.migrate import run_migrations
from database.seed import initialize_database, seed_sample_data
from services.backup_service import create_database_backup, verify_backup_integrity
from services.rate_limiter import reset_rate_limits
from services.security import (
    hash_password,
    verify_password,
    needs_password_rehash,
    has_permission,
    safe_resolve_path,
    save_uploaded_file,
    _totp_at,
    decrypt_totp_secret,
)
from werkzeug.datastructures import FileStorage


TEST_SEC_USN = "1VI23CS099"


@pytest.fixture(scope="module")
def sec_client():
    initialize_database()
    seed_sample_data()
    run_migrations()

    with get_db_connection(commit=True) as conn:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT id FROM departments WHERE code = 'CSE'")
        cse_id = cur.fetchone()["id"]
        cur.execute("SELECT id FROM users WHERE username = %s", (TEST_SEC_USN,))
        if not cur.fetchone():
            cur.execute(
                """
                INSERT INTO users (username, email, password_hash, role, full_name, department_id, email_verified, onboarding_completed)
                VALUES (%s, %s, %s, 'student', 'Security Test Student', %s, 1, 1)
                """,
                (TEST_SEC_USN, "sec99@gecm.edu.in", hash_password("StrongPass@99"), cse_id),
            )
            uid = cur.lastrowid
            cur.execute(
                """
                INSERT INTO students (user_id, usn, full_name, email, mobile, department_id, semester, academic_year, college_name, admission_year)
                VALUES (%s, %s, 'Security Test Student', 'sec99@gecm.edu.in', '9876543219', %s, 6, '2025-26', %s, 2023)
                """,
                (uid, TEST_SEC_USN, cse_id, Config.COLLEGE_NAME),
            )

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client

    with get_db_connection(commit=True) as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM audit_logs WHERE actor_id IN (SELECT id FROM users WHERE username = %s)", (TEST_SEC_USN,))
        cur.execute("DELETE FROM students WHERE usn = %s", (TEST_SEC_USN,))
        cur.execute("DELETE FROM users WHERE username = %s", (TEST_SEC_USN,))


@pytest.fixture(autouse=True)
def _reset_limits():
    reset_rate_limits()


def _csrf(client, path="/login/student"):
    r = client.get(path)
    html = r.get_data(as_text=True)
    m = 'meta name="csrf-token" content="'
    idx = html.find(m)
    assert idx != -1
    s = idx + len(m)
    return html[s : html.find('"', s)]


def test_argon2id_hashing_and_rbac_matrix():
    hashed = hash_password("TestPass@123")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "TestPass@123") is True
    assert verify_password(hashed, "WrongPass") is False
    assert needs_password_rehash(hashed) is False
    assert needs_password_rehash("scrypt:32768:8:1$abc$def") is True

    assert has_permission("student", "application:submit") is True
    assert has_permission("student", "certificate:issue") is False
    assert has_permission("hod", "application:approve_hod") is True
    assert has_permission("hod", "application:approve_principal") is False
    assert has_permission("principal", "application:approve_principal") is True
    assert has_permission("admin", "backup:manage") is True
    assert has_permission("unknown", "profile:view_own") is False


def test_security_headers_and_error_handlers(sec_client):
    r = sec_client.get("/")
    assert r.status_code == 200
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "frame-ancestors 'self'" in (r.headers.get("Content-Security-Policy") or "")
    assert r.headers.get("Permissions-Policy") is not None

    r404 = sec_client.get("/nonexistent-security-page-xyz")
    assert r404.status_code == 404
    assert b"Traceback" not in r404.data

    r405 = sec_client.delete("/")
    assert r405.status_code in (403, 405)


def test_file_upload_magic_bytes_and_path_traversal(sec_client):
    # Reject fake PDF (HTML payload renamed .pdf)
    fake_pdf = FileStorage(stream=io.BytesIO(b"<script>alert(1)</script>"), filename="evil.pdf", content_type="application/pdf")
    rel, err = save_uploaded_file(fake_pdf, "supporting", {"pdf"})
    assert rel is None and "does not match" in err

    # Reject double extension
    double_ext = FileStorage(stream=io.BytesIO(b"%PDF-1.4\n"), filename="doc.php.pdf", content_type="application/pdf")
    rel2, err2 = save_uploaded_file(double_ext, "supporting", {"pdf"})
    assert rel2 is None and "Invalid file type" in err2

    # Valid PDF magic bytes succeed
    good_pdf = FileStorage(stream=io.BytesIO(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n"), filename="bonafide_proof.pdf", content_type="application/pdf")
    rel3, err3 = save_uploaded_file(good_pdf, "supporting", {"pdf"})
    assert err3 is None and rel3.startswith("supporting/")
    abs_saved = safe_resolve_path(Config.UPLOAD_FOLDER, rel3)
    assert abs_saved and os.path.isfile(abs_saved)
    os.remove(abs_saved)

    # Path traversal blocked
    assert safe_resolve_path(Config.UPLOAD_FOLDER, "../../.env") is None
    assert safe_resolve_path(Config.UPLOAD_FOLDER, "..\\..\\config.py") is None


def test_progressive_lockout_and_session_invalidation(sec_client):
    execute_write("UPDATE users SET failed_login_attempts = 0, locked_until = NULL WHERE username = %s", (TEST_SEC_USN,))
    for _ in range(Config.ACCOUNT_LOCKOUT_THRESHOLD):
        csrf = _csrf(sec_client, "/login/student")
        r = sec_client.post(
            "/login/student",
            data={"csrf_token": csrf, "username": TEST_SEC_USN, "password": "WrongPassword!"},
            follow_redirects=True,
        )
        assert b"Invalid credentials" in r.data

    # Next attempt is temporarily locked even with correct password
    csrf = _csrf(sec_client, "/login/student")
    r_locked = sec_client.post(
        "/login/student",
        data={"csrf_token": csrf, "username": TEST_SEC_USN, "password": "StrongPass@99"},
        follow_redirects=True,
    )
    assert b"temporarily locked" in r_locked.data

    # Unlock for subsequent tests
    execute_write("UPDATE users SET failed_login_attempts = 0, locked_until = NULL WHERE username = %s", (TEST_SEC_USN,))


def test_totp_2fa_setup_login_recovery_and_idle_timeout(sec_client):
    csrf = _csrf(sec_client, "/login/student")
    r_login = sec_client.post(
        "/login/student",
        data={"csrf_token": csrf, "username": TEST_SEC_USN, "password": "StrongPass@99"},
        follow_redirects=True,
    )
    assert r_login.status_code == 200
    assert b"Security Test Student" in r_login.data

    # Begin 2FA setup
    csrf = _csrf(sec_client, "/account/settings")
    sec_client.post("/account/2fa/setup", data={"csrf_token": csrf}, follow_redirects=True)
    with sec_client.session_transaction() as sess:
        secret = sess.get("pending_totp_secret")
    assert secret

    # Enable 2FA with valid TOTP + current password
    valid_code = _totp_at(secret, int(time.time() // 30))
    csrf = _csrf(sec_client, "/account/settings")
    r_en = sec_client.post(
        "/account/2fa/enable",
        data={"csrf_token": csrf, "totp_code": valid_code, "current_password": "StrongPass@99"},
        follow_redirects=True,
    )
    assert b"Two-Factor Authentication (2FA) enabled" in r_en.data

    u = query_one("SELECT totp_enabled, totp_secret_enc FROM users WHERE username = %s", (TEST_SEC_USN,))
    assert u["totp_enabled"] == 1
    assert u["totp_secret_enc"] != secret
    assert decrypt_totp_secret(u["totp_secret_enc"]) == secret

    # Log out and test 2FA login
    sec_client.get("/logout", follow_redirects=True)
    csrf = _csrf(sec_client, "/login/student")
    r_step1 = sec_client.post(
        "/login/student",
        data={"csrf_token": csrf, "username": TEST_SEC_USN, "password": "StrongPass@99"},
        follow_redirects=False,
    )
    assert r_step1.status_code == 302 and "/login/2fa" in r_step1.headers["Location"]

    csrf_2fa = _csrf(sec_client, "/login/2fa")
    code2 = _totp_at(secret, int(time.time() // 30))
    r_step2 = sec_client.post(
        "/login/2fa",
        data={"csrf_token": csrf_2fa, "totp_code": code2},
        follow_redirects=True,
    )
    assert b"Security Test Student" in r_step2.data

    # Disable 2FA requires current password
    csrf = _csrf(sec_client, "/account/settings")
    r_dis = sec_client.post(
        "/account/2fa/disable",
        data={"csrf_token": csrf, "current_password": "StrongPass@99"},
        follow_redirects=True,
    )
    assert b"has been disabled" in r_dis.data

    # Idle timeout enforcement
    with sec_client.session_transaction() as sess:
        sess["last_activity_ts"] = int(time.time()) - (Config.IDLE_TIMEOUT_MINUTES * 60 + 120)
    r_idle = sec_client.get("/student/dashboard", follow_redirects=True)
    assert b"expired due to inactivity" in r_idle.data


def test_encrypted_backup_integrity_and_migrations():
    ok, fname = create_database_backup(encrypt=True)
    assert ok and fname.endswith(".sql.enc")
    ok_v, digest = verify_backup_integrity(fname)
    assert ok_v and len(digest) == 64

    # Clean up test backup & sidecar
    abs_b = safe_resolve_path(Config.BACKUP_FOLDER, fname)
    if abs_b and os.path.exists(abs_b):
        os.remove(abs_b)
    if abs_b and os.path.exists(f"{abs_b}.sha256"):
        os.remove(f"{abs_b}.sha256")

    mig = query_one("SELECT version FROM schema_migrations WHERE version = '003_security_indexes'")
    assert mig is not None
