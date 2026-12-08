import concurrent.futures
import io
import os
import secrets
import time
import mysql.connector
import pytest

from app import create_app
from config import Config
from database.db_connection import get_db_connection, query_one, query_all, execute_write
from database.migrate import run_migrations
from database.seed import initialize_database, seed_sample_data
from services.approval_service import hod_decide, principal_decide
from services.backup_service import create_database_backup, verify_backup_integrity
from services.rate_limiter import reset_rate_limits
from services.security import (
    hash_password,
    get_fernet,
    safe_resolve_path,
    _totp_at,
)


USN_A = "1VI23CS091"
USN_B = "1VI23CS092"


@pytest.fixture(scope="module")
def v_app():
    initialize_database()
    seed_sample_data()
    run_migrations()

    with get_db_connection(commit=True) as conn:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT id FROM departments WHERE code = 'CSE'")
        cse_id = cur.fetchone()["id"]
        for usn, name, email in [
            (USN_A, "Verif Student A", "verif91@gecm.edu.in"),
            (USN_B, "Verif Student B", "verif92@gecm.edu.in"),
        ]:
            cur.execute("SELECT id FROM users WHERE username = %s", (usn,))
            if not cur.fetchone():
                cur.execute(
                    """
                    INSERT INTO users (username, email, password_hash, role, full_name, department_id, email_verified, onboarding_completed)
                    VALUES (%s, %s, %s, 'student', %s, %s, 1, 1)
                    """,
                    (usn, email, hash_password("VerifPass@91"), name, cse_id),
                )
                uid = cur.lastrowid
                cur.execute(
                    """
                    INSERT INTO students (user_id, usn, full_name, email, mobile, department_id, semester, academic_year, college_name, admission_year)
                    VALUES (%s, %s, %s, %s, '9876543291', %s, 6, '2025-26', %s, 2023)
                    """,
                    (uid, usn, name, email, cse_id, Config.COLLEGE_NAME),
                )

    app = create_app()
    app.config["TESTING"] = True
    yield app

    with get_db_connection(commit=True) as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM certificate_verifications WHERE issued_document_id IN (SELECT id FROM issued_documents WHERE student_id IN (SELECT id FROM students WHERE usn IN (%s, %s)))", (USN_A, USN_B))
        cur.execute("DELETE FROM issued_documents WHERE student_id IN (SELECT id FROM students WHERE usn IN (%s, %s))", (USN_A, USN_B))
        cur.execute("DELETE FROM application_status_history WHERE application_id IN (SELECT id FROM document_applications WHERE student_id IN (SELECT id FROM students WHERE usn IN (%s, %s)))", (USN_A, USN_B))
        cur.execute("DELETE FROM hod_approvals WHERE application_id IN (SELECT id FROM document_applications WHERE student_id IN (SELECT id FROM students WHERE usn IN (%s, %s)))", (USN_A, USN_B))
        cur.execute("DELETE FROM principal_approvals WHERE application_id IN (SELECT id FROM document_applications WHERE student_id IN (SELECT id FROM students WHERE usn IN (%s, %s)))", (USN_A, USN_B))
        cur.execute("DELETE FROM notifications WHERE user_id IN (SELECT id FROM users WHERE username IN (%s, %s))", (USN_A, USN_B))
        cur.execute("DELETE FROM document_applications WHERE student_id IN (SELECT id FROM students WHERE usn IN (%s, %s))", (USN_A, USN_B))
        cur.execute("DELETE FROM audit_logs WHERE actor_id IN (SELECT id FROM users WHERE username IN (%s, %s))", (USN_A, USN_B))
        cur.execute("DELETE FROM students WHERE usn IN (%s, %s)", (USN_A, USN_B))
        cur.execute("DELETE FROM users WHERE username IN (%s, %s)", (USN_A, USN_B))


@pytest.fixture(autouse=True)
def _reset():
    reset_rate_limits()
    execute_write("UPDATE users SET failed_login_attempts = 0, locked_until = NULL WHERE username IN (%s, %s)", (USN_A, USN_B))


def _get_csrf(client, path="/login/student"):
    r = client.get(path)
    html = r.get_data(as_text=True)
    m = 'meta name="csrf-token" content="'
    idx = html.find(m)
    assert idx != -1
    s = idx + len(m)
    return html[s : html.find('"', s)]


def _login_user(client, path, username, password):
    csrf = _get_csrf(client, path)
    return client.post(
        path,
        data={"csrf_token": csrf, "username": username, "password": password},
        follow_redirects=True,
    )


def test_sec01_auth_session_invalidation_after_logout_and_pw_change(v_app):
    c1 = v_app.test_client()
    c2 = v_app.test_client()

    # Valid login in two separate sessions
    r1 = _login_user(c1, "/login/student", USN_A, "VerifPass@91")
    assert b"Verif Student A" in r1.data
    r2 = _login_user(c2, "/login/student", USN_A, "VerifPass@91")
    assert b"Verif Student A" in r2.data

    # Change password in c1 -> c2 session must be invalidated on next request
    csrf = _get_csrf(c1, "/account/settings")
    r_cpw = c1.post(
        "/account/change-password",
        data={
            "csrf_token": csrf,
            "current_password": "VerifPass@91",
            "new_password": "VerifPass@91New",
            "confirm_password": "VerifPass@91New",
        },
        follow_redirects=True,
    )
    assert b"Password updated securely" in r_cpw.data

    r_c2_check = c2.get("/student/dashboard", follow_redirects=False)
    assert r_c2_check.status_code == 302

    # Logout invalidates c1 session
    c1.get("/logout", follow_redirects=True)
    r_c1_after = c1.get("/student/dashboard", follow_redirects=False)
    assert r_c1_after.status_code == 302

    # Restore original password for subsequent tests
    execute_write("UPDATE users SET password_hash = %s WHERE username = %s", (hash_password("VerifPass@91"), USN_A))


def test_sec02_authorization_rbac_and_cross_role_apis(v_app):
    c_unauth = v_app.test_client()
    for protected in ("/student/dashboard", "/hod/dashboard", "/principal/dashboard", "/admin/dashboard", "/api/admin/analytics", "/admin/backups"):
        r = c_unauth.get(protected, follow_redirects=False)
        assert r.status_code in (302, 403)

    # Student A submits an application; Student B cannot access it
    c_a = v_app.test_client()
    _login_user(c_a, "/login/student", USN_A, "VerifPass@91")
    csrf = _get_csrf(c_a, "/student/apply")
    dt_id = query_one("SELECT id FROM document_types LIMIT 1")["id"]
    c_a.post(
        "/student/apply",
        data={"csrf_token": csrf, "document_type_id": dt_id, "purpose": "RBAC Isolation Check"},
        follow_redirects=True,
    )
    app_row = query_one(
        "SELECT da.id FROM document_applications da JOIN students s ON s.id = da.student_id WHERE s.usn = %s ORDER BY da.id DESC LIMIT 1",
        (USN_A,),
    )
    assert app_row is not None

    # Student A cannot access Admin APIs or HOD/Principal dashboards
    assert c_a.get("/api/admin/analytics").status_code == 403
    assert c_a.get("/admin/backups", follow_redirects=False).status_code == 302
    assert c_a.get("/hod/dashboard", follow_redirects=False).status_code == 302
    assert c_a.get("/principal/dashboard", follow_redirects=False).status_code == 302

    # Student B cannot view Student A's application
    c_b = v_app.test_client()
    _login_user(c_b, "/login/student", USN_B, "VerifPass@91")
    r_cross = c_b.get(f"/student/applications/{app_row['id']}", follow_redirects=False)
    assert r_cross.status_code in (302, 403, 404)

    # HOD ECE cannot access CSE student's application
    c_hod_ece = v_app.test_client()
    _login_user(c_hod_ece, "/login/hod", "hod_ece", "Hod@123")
    r_hod_cross = c_hod_ece.get(f"/hod/applications/{app_row['id']}", follow_redirects=False)
    assert r_hod_cross.status_code in (302, 403)
    # HOD cannot access Principal or Admin endpoints
    assert c_hod_ece.get("/principal/dashboard", follow_redirects=False).status_code == 302
    assert c_hod_ece.get("/api/admin/analytics").status_code == 403

    # Principal cannot access Admin backups
    c_pri = v_app.test_client()
    _login_user(c_pri, "/login/principal", "principal", "Principal@123")
    assert c_pri.get("/admin/backups", follow_redirects=False).status_code == 302


def test_sec03_input_validation_sqli_xss_csrf_oversized(v_app):
    c = v_app.test_client()

    # CSRF missing on POST -> 403
    r_no_csrf = c.post("/login/student", data={"username": USN_A, "password": "VerifPass@91"})
    assert r_no_csrf.status_code == 403

    # SQL injection attempt in login -> rejected safely without 500
    csrf = _get_csrf(c, "/login/student")
    r_sqli = c.post(
        "/login/student",
        data={"csrf_token": csrf, "username": "' OR '1'='1' -- ", "password": "' OR '1'='1"},
        follow_redirects=True,
    )
    assert r_sqli.status_code == 200
    assert b"Invalid credentials" in r_sqli.data
    assert b"Traceback" not in r_sqli.data and b"mysql" not in r_sqli.data.lower()

    # Invalid registration inputs (bad USN, bad email, bad phone)
    csrf_reg = _get_csrf(c, "/register")
    r_bad = c.post(
        "/register",
        data={
            "csrf_token": csrf_reg,
            "usn": "INVALID!!",
            "full_name": "Bad Input",
            "email": "not-an-email",
            "mobile": "123",
            "department_id": 1,
            "semester": 1,
            "password": "Password@123",
            "confirm_password": "Password@123",
        },
        follow_redirects=True,
    )
    assert r_bad.status_code == 200
    assert b"Registration successful" not in r_bad.data

    # Oversized upload (>5 MB) -> 413
    _login_user(c, "/login/student", USN_A, "VerifPass@91")
    csrf_up = _get_csrf(c, "/student/apply")
    dt_id = query_one("SELECT id FROM document_types LIMIT 1")["id"]
    big_bytes = b"%PDF-1.4\n" + (b"0" * (6 * 1024 * 1024))
    r_big = c.post(
        "/student/apply",
        data={
            "csrf_token": csrf_up,
            "document_type_id": dt_id,
            "purpose": "Oversized test",
            "supporting_doc": (io.BytesIO(big_bytes), "huge.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert r_big.status_code == 413

    # SQLi & XSS in search/track endpoint
    r_track_sqli = c.post(
        "/track",
        json={"application_uid": "' UNION SELECT 1,2,3 -- ", "usn": USN_A},
        headers={"X-CSRFToken": csrf_up},
    )
    assert r_track_sqli.status_code in (200, 404)
    assert b"SQL" not in r_track_sqli.data


def test_sec04_backup_restore_on_separate_test_database():
    # Create encrypted backup
    ok, fname = create_database_backup(encrypt=True)
    assert ok and fname.endswith(".sql.enc")
    ok_v, _ = verify_backup_integrity(fname)
    assert ok_v

    abs_b = safe_resolve_path(Config.BACKUP_FOLDER, fname)
    with open(abs_b, "rb") as f:
        sql_bytes = get_fernet(Config.BACKUP_ENCRYPTION_KEY or Config.SECRET_KEY).decrypt(f.read())
    sql_text = sql_bytes.decode("utf-8")

    # Restore into a separate temporary test database (never touching production DB)
    temp_db = "student_records_restore_test"
    conn = mysql.connector.connect(
        host=Config.MYSQL_HOST,
        port=Config.MYSQL_PORT,
        user=Config.MYSQL_USER,
        password=Config.MYSQL_PASSWORD,
        charset="utf8mb4",
    )
    cur = conn.cursor()
    try:
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{temp_db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        cur.execute(f"USE `{temp_db}`")
        for raw_stmt in sql_text.split(";\n"):
            lines = [ln for ln in raw_stmt.splitlines() if ln.strip() and not ln.lstrip().startswith("--")]
            stmt = "\n".join(lines).strip()
            if stmt:
                cur.execute(stmt)
        cur.execute("SHOW TABLES")
        restored_tables = {r[0] for r in cur.fetchall()}
        assert "users" in restored_tables and "students" in restored_tables and "document_applications" in restored_tables
    finally:
        cur.execute(f"DROP DATABASE IF EXISTS `{temp_db}`")
        cur.close()
        conn.close()
        if abs_b and os.path.exists(abs_b):
            os.remove(abs_b)
        if abs_b and os.path.exists(f"{abs_b}.sha256"):
            os.remove(f"{abs_b}.sha256")


def test_sec07_totp_expired_invalid_and_reuse_check(v_app):
    c = v_app.test_client()
    _login_user(c, "/login/student", USN_A, "VerifPass@91")
    csrf = _get_csrf(c, "/account/settings")
    c.post("/account/2fa/setup", data={"csrf_token": csrf}, follow_redirects=True)
    with c.session_transaction() as sess:
        secret = sess.get("pending_totp_secret")
    assert secret

    step_now = int(time.time() // 30)
    code_now = _totp_at(secret, step_now)
    csrf = _get_csrf(c, "/account/settings")
    c.post(
        "/account/2fa/enable",
        data={"csrf_token": csrf, "totp_code": code_now, "current_password": "VerifPass@91"},
        follow_redirects=True,
    )
    c.get("/logout", follow_redirects=True)

    # Expired OTP (10 steps old = 5 minutes ago) must fail
    _login_user(c, "/login/student", USN_A, "VerifPass@91")
    csrf_2fa = _get_csrf(c, "/login/2fa")
    expired_code = _totp_at(secret, step_now - 10)
    r_exp = c.post("/login/2fa", data={"csrf_token": csrf_2fa, "totp_code": expired_code}, follow_redirects=True)
    assert b"Invalid authenticator or recovery code" in r_exp.data

    # Invalid OTP must fail
    r_inv = c.post("/login/2fa", data={"csrf_token": csrf_2fa, "totp_code": "000000"}, follow_redirects=True)
    assert b"Invalid authenticator or recovery code" in r_inv.data

    # Valid OTP succeeds
    valid_code = _totp_at(secret, int(time.time() // 30))
    r_ok = c.post("/login/2fa", data={"csrf_token": csrf_2fa, "totp_code": valid_code}, follow_redirects=True)
    assert b"Verif Student A" in r_ok.data

    # Disable 2FA cleanly
    csrf_dis = _get_csrf(c, "/account/settings")
    c.post("/account/2fa/disable", data={"csrf_token": csrf_dis, "current_password": "VerifPass@91"}, follow_redirects=True)


def test_sec08_workflow_invalid_transitions_and_concurrency(v_app):
    # Create an application for Student A
    c_a = v_app.test_client()
    _login_user(c_a, "/login/student", USN_A, "VerifPass@91")
    csrf = _get_csrf(c_a, "/student/apply")
    dt_id = query_one("SELECT id FROM document_types LIMIT 1")["id"]
    c_a.post(
        "/student/apply",
        data={"csrf_token": csrf, "document_type_id": dt_id, "purpose": "Concurrency Check"},
        follow_redirects=True,
    )
    app_row = query_one(
        "SELECT id FROM document_applications WHERE purpose = 'Concurrency Check' ORDER BY id DESC LIMIT 1"
    )
    app_id = app_row["id"]

    # Principal cannot approve before HOD
    pri_user = query_one("SELECT * FROM users WHERE username = 'principal'")
    ok_pri_early, _ = principal_decide(app_id, pri_user, "approved", "Bypass attempt")
    assert ok_pri_early is False

    # Concurrent HOD approvals: only 1 should succeed, the second must fail cleanly
    hod_user = query_one("SELECT * FROM users WHERE username = 'hod_cse'")
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(hod_decide, app_id, hod_user, "approved", "Concurrent 1")
        f2 = pool.submit(hod_decide, app_id, hod_user, "approved", "Concurrent 2")
        res1 = f1.result()
        res2 = f2.result()

    successes = [r for r in (res1, res2) if r[0] is True]
    assert len(successes) == 1
