import io
import os
import re
import secrets
import pytest
from app import create_app
from database.db_connection import query_one, execute_write
from database.seed import initialize_database, seed_sample_data


@pytest.fixture(scope="module")
def client():
    from werkzeug.security import generate_password_hash
    from database.db_connection import get_db_connection
    from config import Config

    initialize_database()
    seed_sample_data()

    # Seed temporary test students for pytest, then clean up test student data after suite
    with get_db_connection(commit=True) as conn:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT id FROM departments WHERE code = 'CSE'")
        cse_id = cur.fetchone()["id"]
        for usn, name, email in [
            ("1VI23CS001", "Aarav Sharma", "aarav.test@gecm.edu.in"),
            ("1VI23CS002", "Priya Nair", "priya.test@gecm.edu.in"),
        ]:
            cur.execute("SELECT id FROM users WHERE username = %s", (usn,))
            u = cur.fetchone()
            if not u:
                cur.execute(
                    """
                    INSERT INTO users (username, email, password_hash, role, full_name, department_id, email_verified, onboarding_completed)
                    VALUES (%s, %s, %s, 'student', %s, %s, 1, 1)
                    """,
                    (usn, email, generate_password_hash("Student@123"), name, cse_id),
                )
                uid = cur.lastrowid
                cur.execute(
                    """
                    INSERT INTO students (user_id, usn, full_name, email, mobile, department_id, semester, academic_year, college_name, admission_year)
                    VALUES (%s, %s, %s, %s, '9876543210', %s, 6, '2025-26', %s, 2023)
                    """,
                    (uid, usn, name, email, cse_id, Config.COLLEGE_NAME),
                )
        cur.close()

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c

    # Clean up test-created student/application/certificate records so live portal starts clean
    execute_write("DELETE FROM certificate_verifications WHERE issued_document_id IN (SELECT id FROM issued_documents WHERE student_id IN (SELECT id FROM students WHERE usn IN ('1VI23CS001', '1VI23CS002') OR usn LIKE '1VI25%' OR usn LIKE '1VI26%' OR usn LIKE '4HG25%'))")
    execute_write("DELETE FROM issued_documents WHERE student_id IN (SELECT id FROM students WHERE usn IN ('1VI23CS001', '1VI23CS002') OR usn LIKE '1VI25%' OR usn LIKE '1VI26%' OR usn LIKE '4HG25%')")
    execute_write("DELETE FROM document_applications WHERE purpose LIKE 'Passport Verification%' OR purpose LIKE 'HOD Reject Test%' OR purpose LIKE 'Bulk Test%' OR purpose LIKE 'Testing invalid upload%'")
    execute_write("DELETE FROM students WHERE usn IN ('1VI23CS001', '1VI23CS002') OR usn LIKE '1VI25%' OR usn LIKE '1VI26%' OR usn LIKE '4HG25%'")
    execute_write("DELETE FROM users WHERE role = 'student' AND (username IN ('1VI23CS001', '1VI23CS002') OR username LIKE '1VI25%' OR username LIKE '1VI26%' OR username LIKE '4HG25%')")


def _get_csrf(client, url):
    resp = client.get(url)
    assert resp.status_code == 200
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True))
    assert m, f"CSRF token not found on {url}"
    return m.group(1)


def _login(client, route, username, password):
    csrf = _get_csrf(client, route)
    return client.post(
        route,
        data={"csrf_token": csrf, "username": username, "password": password},
        follow_redirects=True,
    )


def test_public_pages(client):
    for path in ["/", "/about", "/services", "/documents", "/how-it-works", "/help", "/contact", "/verify", "/login"]:
        resp = client.get(path)
        assert resp.status_code == 200, f"Failed {path}"


def test_invalid_login_and_rbac(client):
    resp = _login(client, "/login/student", "1VI23CS001", "WrongPassword!")
    assert b"Invalid credentials" in resp.data

    # Unauthenticated access redirects
    resp = client.get("/student/dashboard", follow_redirects=False)
    assert resp.status_code == 302

    # Log in as student and verify cannot access HOD/Principal/Admin
    resp = _login(client, "/login/student", "1VI23CS001", "Student@123")
    assert b"Aarav Sharma" in resp.data
    for forbidden_url in ["/hod/dashboard", "/principal/dashboard", "/admin/dashboard"]:
        r = client.get(forbidden_url, follow_redirects=True)
        assert b"Unauthorized" in r.data

    client.get("/logout", follow_redirects=True)


def test_student_registration_and_duplicate_usn(client, monkeypatch):
    monkeypatch.setattr("routes.auth_routes.is_smtp_configured", lambda: False)
    monkeypatch.setattr("services.validators.Config.EMAIL_CHECK_MX", False)
    unique_usn = f"4HG25CS{secrets.randbelow(900) + 100}"
    csrf = _get_csrf(client, "/register")
    resp = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "usn": unique_usn,
            "title": "Mr.",
            "full_name": "Test Student Reg",
            "parent_rel": "S/o",
            "parent_name": "Ramesh Reg",
            "email": f"{unique_usn.lower()}@vits.edu.in",
            "mobile": "9876500001",
            "department_id": 1,
            "semester": 2,
            "academic_year": "2025-26",
            "admission_year": 2025,
            "password": "Password@123",
            "confirm_password": "Password@123",
            "agree_terms": "yes",
            "agree_privacy": "yes",
        },
        follow_redirects=True,
    )
    assert b"Registration successful" in resp.data

    # Duplicate USN should be rejected
    csrf2 = _get_csrf(client, "/register")
    resp2 = client.post(
        "/register",
        data={
            "csrf_token": csrf2,
            "usn": unique_usn,
            "title": "Mr.",
            "full_name": "Duplicate Student",
            "parent_rel": "S/o",
            "parent_name": "Ramesh Dup",
            "email": f"dup_{unique_usn.lower()}@vits.edu.in",
            "mobile": "9876500002",
            "department_id": 1,
            "semester": 2,
            "academic_year": "2025-26",
            "admission_year": 2025,
            "password": "Password@123",
            "confirm_password": "Password@123",
            "agree_terms": "yes",
            "agree_privacy": "yes",
        },
        follow_redirects=True,
    )
    assert b"already registered" in resp2.data


def test_invalid_file_upload_rejected(client):
    _login(client, "/login/student", "1VI23CS001", "Student@123")
    csrf = _get_csrf(client, "/student/apply")
    bonafide = query_one("SELECT id FROM document_types WHERE code = 'BONAFIDE'")
    resp = client.post(
        "/student/apply",
        data={
            "csrf_token": csrf,
            "document_type_id": bonafide["id"],
            "purpose": "Testing invalid upload",
            "supporting_doc": (io.BytesIO(b"bad"), "malware.exe"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Invalid file type" in resp.data
    client.get("/logout", follow_redirects=True)


def test_full_end_to_end_approval_and_qr_verification(client):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()
    # 1. Student submits Bonafide application
    _login(client, "/login/student", "1VI23CS001", "Student@123")
    csrf = _get_csrf(client, "/student/apply")
    bonafide = query_one("SELECT id FROM document_types WHERE code = 'BONAFIDE'")
    purpose = f"Passport Verification {secrets.token_hex(3)}"
    resp = client.post(
        "/student/apply",
        data={
            "csrf_token": csrf,
            "document_type_id": bonafide["id"],
            "purpose": purpose,
        },
        follow_redirects=True,
    )
    assert b"submitted successfully" in resp.data
    app_row = query_one("SELECT * FROM document_applications WHERE purpose = %s", (purpose,))
    assert app_row is not None
    app_id = app_row["id"]
    client.get("/logout", follow_redirects=True)

    # 2. Admin cannot verify or issue before Principal first approval
    _login(client, "/login/admin", "admin", "Admin@123")
    csrf_adm = _get_csrf(client, f"/admin/documents/{app_id}")
    resp_blk = client.post(
        f"/admin/documents/{app_id}",
        data={"csrf_token": csrf_adm, "decision": "verified", "remarks": "Premature"},
        follow_redirects=True,
    )
    assert b"Principal first approval" in resp_blk.data
    client.get("/logout", follow_redirects=True)

    # 3. Other dept HOD (AIDS) cannot access CSE student's application
    _login(client, "/login/hod", "hod_aids", "Hod@123")
    resp_other = client.get(f"/hod/applications/{app_id}")
    assert resp_other.status_code == 403
    client.get("/logout", follow_redirects=True)

    # 4. CSE HOD verifies and recommends
    _login(client, "/login/hod", "hod_cse", "Hod@123")
    csrf_hod = _get_csrf(client, f"/hod/applications/{app_id}")
    resp_hod = client.post(
        f"/hod/applications/{app_id}",
        data={"csrf_token": csrf_hod, "decision": "approved", "remarks": "Verified student record."},
        follow_redirects=True,
    )
    assert b"forwarded to Principal" in resp_hod.data
    client.get("/logout", follow_redirects=True)

    # 5. Principal returns for clarification to student, student resubmits, HOD recommends again
    _login(client, "/login/principal", "principal", "Principal@123")
    csrf_pri = _get_csrf(client, f"/principal/applications/{app_id}")
    resp_ret = client.post(
        f"/principal/applications/{app_id}",
        data={
            "csrf_token": csrf_pri,
            "decision": "returned",
            "returned_to_stage": "submitted",
            "remarks": "Specify passport office city.",
        },
        follow_redirects=True,
    )
    assert b"returned" in resp_ret.data
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/student", "1VI23CS001", "Student@123")
    csrf_resub = _get_csrf(client, f"/student/applications/{app_id}")
    resp_resub = client.post(
        f"/student/applications/{app_id}",
        data={"csrf_token": csrf_resub, "purpose": f"{purpose} - Bengaluru RPO"},
        follow_redirects=True,
    )
    assert b"resubmitted successfully" in resp_resub.data
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/hod", "hod_cse", "Hod@123")
    csrf_hod2 = _get_csrf(client, f"/hod/applications/{app_id}")
    client.post(
        f"/hod/applications/{app_id}",
        data={"csrf_token": csrf_hod2, "decision": "approved", "remarks": "Re-verified."},
        follow_redirects=True,
    )
    client.get("/logout", follow_redirects=True)

    # 6. Principal First Approves -> forwards to Admin Office
    _login(client, "/login/principal", "principal", "Principal@123")
    csrf_pri2 = _get_csrf(client, f"/principal/applications/{app_id}")
    resp_app = client.post(
        f"/principal/applications/{app_id}",
        data={"csrf_token": csrf_pri2, "decision": "approved", "remarks": "First approval granted."},
        follow_redirects=True,
    )
    assert b"forwarded to Admin Office" in resp_app.data
    client.get("/logout", follow_redirects=True)

    # 6b. Admin Office verifies & forwards back to Principal for Final Digital Verification
    _login(client, "/login/admin", "admin", "Admin@123")
    csrf_adm2 = _get_csrf(client, f"/admin/documents/{app_id}")
    resp_adm2 = client.post(
        f"/admin/documents/{app_id}",
        data={"csrf_token": csrf_adm2, "decision": "verified", "remarks": "Student records verified."},
        follow_redirects=True,
    )
    assert b"forwarded to Principal" in resp_adm2.data
    client.get("/logout", follow_redirects=True)

    # 6c. Principal performs Final Digital Verification -> issues certificate
    _login(client, "/login/principal", "principal", "Principal@123")
    csrf_pri_final = _get_csrf(client, f"/principal/applications/{app_id}")
    resp_final = client.post(
        f"/principal/applications/{app_id}",
        data={"csrf_token": csrf_pri_final, "stage": "final_verification", "decision": "verified", "remarks": "Digitally verified."},
        follow_redirects=True,
    )
    assert b"digital verification completed" in resp_final.data
    client.get("/logout", follow_redirects=True)

    # 7. Admin can preview issued PDF
    _login(client, "/login/admin", "admin", "Admin@123")
    prev_resp = client.get(f"/admin/documents/{app_id}/preview?issued=1")
    assert prev_resp.status_code == 200
    assert prev_resp.mimetype == "application/pdf"
    issued = query_one("SELECT * FROM issued_documents WHERE application_id = %s", (app_id,))
    assert issued is not None
    client.get("/logout", follow_redirects=True)

    # 8. Student views & downloads PDF, and cannot access another student's doc
    _login(client, "/login/student", "1VI23CS001", "Student@123")
    dl = client.get(f"/student/documents/{issued['id']}/download")
    assert dl.status_code == 200
    assert dl.mimetype == "application/pdf"
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/student", "1VI23CS002", "Student@123")
    dl_forbidden = client.get(f"/student/documents/{issued['id']}/download")
    assert dl_forbidden.status_code == 403
    client.get("/logout", follow_redirects=True)

    # 9. Public QR Certificate Verification
    ver_resp = client.get(f"/verify/{issued['verification_id']}")
    assert ver_resp.status_code == 200
    assert b"CRYPTOGRAPHICALLY VERIFIED" in ver_resp.data
    assert b"Aarav Sharma" in ver_resp.data

    bad_ver = client.get("/verify/VRF-INVALID000")
    assert b"Invalid or Unrecognized Certificate ID" in bad_ver.data


def test_hod_and_principal_rejections(client):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()
    _login(client, "/login/student", "1VI23CS002", "Student@123")
    csrf = _get_csrf(client, "/student/apply")
    study = query_one("SELECT id FROM document_types WHERE code = 'STUDY'")
    p1 = f"HOD Reject Test {secrets.token_hex(3)}"
    client.post("/student/apply", data={"csrf_token": csrf, "document_type_id": study["id"], "purpose": p1}, follow_redirects=True)
    app1 = query_one("SELECT id FROM document_applications WHERE purpose = %s", (p1,))
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/hod", "hod_cse", "Hod@123")
    csrf_h = _get_csrf(client, f"/hod/applications/{app1['id']}")
    r = client.post(
        f"/hod/applications/{app1['id']}",
        data={"csrf_token": csrf_h, "decision": "rejected", "remarks": "Incomplete semester fee."},
        follow_redirects=True,
    )
    assert b"rejected with remarks" in r.data
    client.get("/logout", follow_redirects=True)


def test_privacy_terms_and_404(client):
    assert client.get("/privacy-policy").status_code == 200
    assert client.get("/terms").status_code == 200
    r404 = client.get("/this-route-does-not-exist-xyz")
    assert r404.status_code == 404
    assert b"Page Not Found" in r404.data


def test_email_verification_and_token_reuse(client, monkeypatch):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()
    monkeypatch.setattr("routes.auth_routes.is_smtp_configured", lambda: False)
    monkeypatch.setattr("services.validators.Config.EMAIL_CHECK_MX", False)

    usn = f"4HG25CS{secrets.randbelow(900) + 100}"
    csrf = _get_csrf(client, "/register")
    client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "usn": usn,
            "title": "Ms.",
            "full_name": "Verify Test Student",
            "parent_rel": "D/o",
            "parent_name": "Suresh Test",
            "email": f"{usn.lower()}@gecm.edu.in",
            "mobile": "9876543299",
            "department_id": 1,
            "semester": 2,
            "academic_year": "2025-26",
            "admission_year": 2025,
            "password": "Password@123",
            "confirm_password": "Password@123",
            "agree_terms": "yes",
            "agree_privacy": "yes",
        },
        follow_redirects=True,
    )
    user = query_one("SELECT id, email_verified, email_verification_token FROM users WHERE username = %s", (usn,))
    assert user is not None
    assert user["email_verified"] == 0
    token = user["email_verification_token"]
    assert token

    # Verify email
    v_resp = client.get(f"/verify-email/{token}", follow_redirects=True)
    assert b"verified successfully" in v_resp.data
    user_after = query_one("SELECT email_verified, email_verification_token FROM users WHERE id = %s", (user["id"],))
    assert user_after["email_verified"] == 1
    assert user_after["email_verification_token"] is None

    # Prevent token reuse
    v_reuse = client.get(f"/verify-email/{token}", follow_redirects=True)
    assert b"Invalid or already used" in v_reuse.data


def test_password_reset_flow(client, monkeypatch):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()
    monkeypatch.setattr("routes.auth_routes.is_smtp_configured", lambda: False)
    monkeypatch.setattr("services.validators.Config.EMAIL_CHECK_MX", False)

    usn = f"4HG25EC{secrets.randbelow(900) + 100}"
    csrf = _get_csrf(client, "/register")
    client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "usn": usn,
            "title": "Mr.",
            "full_name": "Reset Test Student",
            "parent_rel": "S/o",
            "parent_name": "Mahesh Test",
            "email": f"{usn.lower()}@gecm.edu.in",
            "mobile": "9876543288",
            "department_id": 1,
            "semester": 2,
            "academic_year": "2025-26",
            "admission_year": 2025,
            "password": "Password@123",
            "confirm_password": "Password@123",
            "agree_terms": "yes",
            "agree_privacy": "yes",
        },
        follow_redirects=True,
    )

    csrf_fp = _get_csrf(client, "/forgot-password")
    client.post("/forgot-password", data={"csrf_token": csrf_fp, "identifier": usn}, follow_redirects=True)
    u = query_one("SELECT reset_token FROM users WHERE username = %s", (usn,))
    assert u and u["reset_token"]

    csrf_rp = _get_csrf(client, f"/reset-password/{u['reset_token']}")
    r = client.post(
        f"/reset-password/{u['reset_token']}",
        data={"csrf_token": csrf_rp, "password": "NewPassword@99", "confirm_password": "NewPassword@99"},
        follow_redirects=True,
    )
    assert b"reset successfully" in r.data

    # Log in with new password
    l_resp = _login(client, "/login/student", usn, "NewPassword@99")
    assert b"Reset Test Student" in l_resp.data
    client.get("/logout", follow_redirects=True)


def test_rate_limiting_and_error_logging(client):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()

    for _ in range(10):
        _login(client, "/login/student", "1VI23CS001", "WrongPass123")
    blocked = _login(client, "/login/student", "1VI23CS001", "WrongPass123")
    assert blocked.status_code == 429
    assert b"Too Many Requests" in blocked.data
    reset_rate_limits()
    execute_write("UPDATE users SET failed_login_attempts = 0, locked_until = NULL WHERE username = '1VI23CS001'")
    assert os.path.exists("logs/app.log")


def test_admin_database_backup_and_rbac(client):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()

    # Student cannot access backups
    _login(client, "/login/student", "1VI23CS001", "Student@123")
    r_stu = client.get("/admin/backups", follow_redirects=True)
    assert b"Unauthorized" in r_stu.data
    client.get("/logout", follow_redirects=True)

    # Admin can create and download backup
    _login(client, "/login/admin", "admin", "Admin@123")
    csrf_b = _get_csrf(client, "/admin/backups")
    r_create = client.post("/admin/backups", data={"csrf_token": csrf_b}, follow_redirects=True)
    assert b"Database backup created" in r_create.data
    client.get("/logout", follow_redirects=True)


def test_account_deletion_retention_and_onboarding(client, monkeypatch):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()
    monkeypatch.setattr("routes.auth_routes.is_smtp_configured", lambda: False)
    monkeypatch.setattr("services.validators.Config.EMAIL_CHECK_MX", False)

    usn = f"4HG25ME{secrets.randbelow(900) + 100}"
    csrf = _get_csrf(client, "/register")
    client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "usn": usn,
            "title": "Mr.",
            "full_name": "Delete Test Student",
            "parent_rel": "S/o",
            "parent_name": "Raju Test",
            "email": f"{usn.lower()}@gecm.edu.in",
            "mobile": "9876543277",
            "department_id": 1,
            "semester": 2,
            "academic_year": "2025-26",
            "admission_year": 2025,
            "password": "Password@123",
            "confirm_password": "Password@123",
            "agree_terms": "yes",
            "agree_privacy": "yes",
        },
        follow_redirects=True,
    )
    _login(client, "/login/student", usn, "Password@123")

    # Complete onboarding
    csrf_ob = _get_csrf(client, "/account/settings")
    client.post("/onboarding/complete", data={"csrf_token": csrf_ob}, follow_redirects=True)
    u_ob = query_one("SELECT onboarding_completed FROM users WHERE username = %s", (usn,))
    assert u_ob["onboarding_completed"] == 1

    # Deactivate account
    csrf_del = _get_csrf(client, "/account/settings")
    r_del = client.post(
        "/account/delete",
        data={
            "csrf_token": csrf_del,
            "current_password": "Password@123",
            "confirm_delete": "yes",
            "reason": "Completed testing",
        },
        follow_redirects=True,
    )
    assert b"deactivated" in r_del.data

    # Verify user deactivated but student record retained
    u_after = query_one("SELECT is_active, deleted_at FROM users WHERE username = %s", (usn,))
    s_after = query_one("SELECT id FROM students WHERE usn = %s", (usn,))
    assert u_after["is_active"] == 0
    assert u_after["deleted_at"] is not None
    assert s_after is not None

    # Verify deactivated user cannot log in
    r_login_again = _login(client, "/login/student", usn, "Password@123")
    assert b"deactivated" in r_login_again.data or b"Invalid credentials" in r_login_again.data


def test_security_page_last_login_banner_and_ping(client):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()

    r_sec = client.get("/security")
    assert r_sec.status_code == 200
    assert b"SHA-256 Document Hashing" in r_sec.data

    r_dash = _login(client, "/login/student", "1VI23CS001", "Student@123")
    assert b"Security Status:" in r_dash.data

    r_ping = client.get("/session/ping")
    assert r_ping.status_code == 200
    assert r_ping.get_json()["ok"] is True
    client.get("/logout", follow_redirects=True)


def test_public_track_application_widget_and_verify_crypto(client):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()

    # Submit a Bonafide application
    _login(client, "/login/student", "1VI23CS001", "Student@123")
    csrf = _get_csrf(client, "/student/apply")
    bonafide = query_one("SELECT id FROM document_types WHERE code = 'BONAFIDE'")
    purpose = f"Bulk Test {secrets.token_hex(3)}"
    client.post("/student/apply", data={"csrf_token": csrf, "document_type_id": bonafide["id"], "purpose": purpose}, follow_redirects=True)
    app_row = query_one("SELECT id, application_uid FROM document_applications WHERE purpose = %s", (purpose,))
    client.get("/logout", follow_redirects=True)

    # Public track API without login
    r_home = client.get("/")
    csrf_home = re.search(r'name="csrf-token"\s+content="([^"]+)"', r_home.get_data(as_text=True)).group(1)
    r_track = client.post(
        "/api/track-application",
        json={"application_uid": app_row["application_uid"], "usn": "1VI23CS001"},
        headers={"X-CSRFToken": csrf_home},
    )
    assert r_track.status_code == 200
    assert r_track.get_json()["found"] is True

    # HOD preview draft + bulk approve
    _login(client, "/login/hod", "hod_cse", "Hod@123")
    assert client.get(f"/hod/applications/{app_row['id']}/preview-draft").status_code == 200
    csrf_h = _get_csrf(client, "/hod/applications")
    r_bulk_h = client.post("/hod/applications/bulk-approve", data={"csrf_token": csrf_h, "app_ids": str(app_row["id"])}, follow_redirects=True)
    assert b"Bulk approval complete" in r_bulk_h.data
    client.get("/logout", follow_redirects=True)

    # Principal preview draft + bulk first approve -> Admin verifies -> Principal final digital verification
    _login(client, "/login/principal", "principal", "Principal@123")
    assert client.get(f"/principal/applications/{app_row['id']}/preview-draft").status_code == 200
    csrf_p = _get_csrf(client, "/principal/applications")
    r_bulk_p = client.post("/principal/applications/bulk-approve", data={"csrf_token": csrf_p, "app_ids": str(app_row["id"])}, follow_redirects=True)
    assert b"Bulk final approval complete" in r_bulk_p.data
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/admin", "admin", "Admin@123")
    csrf_a = _get_csrf(client, f"/admin/documents/{app_row['id']}")
    client.post(f"/admin/documents/{app_row['id']}", data={"csrf_token": csrf_a, "decision": "verified", "remarks": "Verified"}, follow_redirects=True)
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/principal", "principal", "Principal@123")
    csrf_pf = _get_csrf(client, f"/principal/applications/{app_row['id']}")
    client.post(f"/principal/applications/{app_row['id']}", data={"csrf_token": csrf_pf, "stage": "final_verification", "decision": "verified", "remarks": "Digitally verified"}, follow_redirects=True)
    client.get("/logout", follow_redirects=True)

    issued = query_one("SELECT verification_id, sha256_hash FROM issued_documents WHERE application_id = %s", (app_row["id"],))
    assert issued and issued["sha256_hash"] and len(issued["sha256_hash"]) == 64

    # Public /verify shows Cryptographically Verified shield, SHA-256, timeline, and PDF download
    r_ver = client.get(f"/verify/{issued['verification_id']}")
    assert r_ver.status_code == 200
    assert b"CRYPTOGRAPHICALLY VERIFIED" in r_ver.data
    assert issued["sha256_hash"].encode() in r_ver.data
    assert b"Student Applied" in r_ver.data
    assert b"HOD Verified" in r_ver.data
    assert b"Principal Approved" in r_ver.data

    r_dl = client.get(f"/verify/{issued['verification_id']}/download")
    assert r_dl.status_code == 200
    assert r_dl.mimetype == "application/pdf"

    # Tamper detection: alter stored sha256_hash and confirm /verify rejects it
    execute_write("UPDATE certificate_verifications SET sha256_hash = %s WHERE verification_id = %s", ("0" * 64, issued["verification_id"]))
    r_tampered = client.get(f"/verify/{issued['verification_id']}")
    assert b"Integrity Mismatch" in r_tampered.data

    # Public POST /track route shows 4-step tracker & Download Official PDF button
    r_home2 = client.get("/")
    csrf_home2 = re.search(r'name="csrf-token"\s+content="([^"]+)"', r_home2.get_data(as_text=True)).group(1)
    r_track_post = client.post(
        "/track",
        data={"csrf_token": csrf_home2, "track_app_id": app_row["application_uid"], "track_usn": "1VI23CS001"},
        follow_redirects=True,
    )
    assert r_track_post.status_code == 200
    assert b"Application Submitted" in r_track_post.data
    assert b"Download Official PDF" in r_track_post.data


def test_pdf_tamper_verification_revocation_analytics_audit_and_bulk_csv(client):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()

    # 1. Submit & issue an application
    _login(client, "/login/student", "1VI23CS001", "Student@123")
    csrf = _get_csrf(client, "/student/apply")
    bonafide = query_one("SELECT id FROM document_types WHERE code = 'BONAFIDE'")
    purpose = f"Audit & Revoke Test {secrets.token_hex(3)}"
    client.post("/student/apply", data={"csrf_token": csrf, "document_type_id": bonafide["id"], "purpose": purpose}, follow_redirects=True)
    app_row = query_one("SELECT id FROM document_applications WHERE purpose = %s", (purpose,))
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/hod", "hod_cse", "Hod@123")
    csrf_h = _get_csrf(client, f"/hod/applications/{app_row['id']}")
    client.post(f"/hod/applications/{app_row['id']}", data={"csrf_token": csrf_h, "decision": "approved", "remarks": "OK"}, follow_redirects=True)
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/principal", "principal", "Principal@123")
    csrf_p = _get_csrf(client, f"/principal/applications/{app_row['id']}")
    client.post(f"/principal/applications/{app_row['id']}", data={"csrf_token": csrf_p, "decision": "approved", "remarks": "First approval"}, follow_redirects=True)
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/admin", "admin", "Admin@123")
    csrf_a = _get_csrf(client, f"/admin/documents/{app_row['id']}")
    client.post(f"/admin/documents/{app_row['id']}", data={"csrf_token": csrf_a, "decision": "verified", "remarks": "Verified"}, follow_redirects=True)
    client.get("/logout", follow_redirects=True)

    _login(client, "/login/principal", "principal", "Principal@123")
    csrf_pf = _get_csrf(client, f"/principal/applications/{app_row['id']}")
    client.post(f"/principal/applications/{app_row['id']}", data={"csrf_token": csrf_pf, "stage": "final_verification", "decision": "verified", "remarks": "Digitally verified"}, follow_redirects=True)
    client.get("/logout", follow_redirects=True)

    issued = query_one("SELECT file_path, verification_id FROM issued_documents WHERE application_id = %s", (app_row["id"],))
    assert issued is not None

    # 2. Drag-and-Drop PDF Tamper Verification (/api/verify-pdf)
    from config import Config
    pdf_abs = os.path.join(Config.GENERATED_DOCUMENTS_FOLDER, issued["file_path"])
    r_home = client.get("/verify")
    csrf_v = re.search(r'name="csrf-token"\s+content="([^"]+)"', r_home.get_data(as_text=True)).group(1)

    with open(pdf_abs, "rb") as pf:
        r_auth = client.post(
            "/api/verify-pdf",
            data={"pdf_file": (pf, "cert.pdf")},
            headers={"X-CSRFToken": csrf_v},
            content_type="multipart/form-data",
        )
    assert r_auth.status_code == 200
    assert r_auth.get_json()["status"] == "authentic"

    # Non-PDF rejected cleanly
    r_bad_type = client.post(
        "/api/verify-pdf",
        data={"pdf_file": (io.BytesIO(b"hello"), "notes.txt")},
        headers={"X-CSRFToken": csrf_v},
        content_type="multipart/form-data",
    )
    assert r_bad_type.status_code == 400

    # Tampered PDF bytes detected
    r_tamper_pdf = client.post(
        "/api/verify-pdf",
        data={"pdf_file": (io.BytesIO(b"%PDF-1.4\ntampered bytes"), "tampered.pdf")},
        headers={"X-CSRFToken": csrf_v},
        content_type="multipart/form-data",
    )
    assert r_tamper_pdf.get_json()["status"] == "tampered"

    # 3. Admin Analytics API, Audit Trail, Bulk CSV Import, and Revocation
    _login(client, "/login/admin", "admin", "Admin@123")
    r_ana = client.get("/api/admin/analytics")
    assert r_ana.status_code == 200
    ana_json = r_ana.get_json()
    assert "kpis" in ana_json and "by_doc_type" in ana_json and "by_department" in ana_json

    r_audit = client.get("/admin/audit-logs")
    assert r_audit.status_code == 200
    r_audit_csv = client.get("/admin/audit-logs/export")
    assert r_audit_csv.status_code == 200 and r_audit_csv.mimetype == "text/csv"

    # Bulk CSV preview with valid + invalid row
    csv_data = (
        "usn,full_name,email,branch,semester,admission_year,phone\n"
        "1VI26CS801,Valid Bulk Student,valid.bulk801@gecm.ac.in,Computer Science & Engineering,5,2023,9845100801\n"
        "BADUSN,Invalid Student,bad_email,Unknown Branch,9,2023,123\n"
    )
    csrf_b = _get_csrf(client, "/admin/students/bulk-import")
    r_prev = client.post(
        "/admin/students/bulk-import",
        data={"csrf_token": csrf_b, "step": "preview", "csv_file": (io.BytesIO(csv_data.encode()), "test.csv")},
        content_type="multipart/form-data",
    )
    assert r_prev.status_code == 200
    assert b"Valid Bulk Student" in r_prev.data
    assert b"Invalid VTU USN format" in r_prev.data

    # Revoke certificate and verify public /verify shows CERTIFICATE REVOKED
    csrf_rev = _get_csrf(client, f"/admin/documents/{app_row['id']}")
    r_rev = client.post(
        f"/admin/documents/{app_row['id']}/revoke",
        data={"csrf_token": csrf_rev, "reason": "Test revocation"},
        follow_redirects=True,
    )
    assert b"revoked successfully" in r_rev.data
    client.get("/logout", follow_redirects=True)

    r_ver_revoked = client.get(f"/verify/{issued['verification_id']}")
    assert b"CERTIFICATE REVOKED" in r_ver_revoked.data
    assert b"Test revocation" in r_ver_revoked.data

    # Clean up test application
    execute_write("DELETE FROM certificate_verifications WHERE verification_id = %s", (issued["verification_id"],))
    execute_write("DELETE FROM issued_documents WHERE application_id = %s", (app_row["id"],))
    execute_write("DELETE FROM document_applications WHERE id = %s", (app_row["id"],))
