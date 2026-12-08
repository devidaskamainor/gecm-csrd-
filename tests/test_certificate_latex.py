import os
import re
import secrets
import shutil
import pytest
from werkzeug.security import generate_password_hash
from app import create_app
from config import Config
from database.db_connection import get_db_connection, query_one, execute_write
from database.seed import initialize_database, seed_sample_data
from services.certificate_service import escape_latex


@pytest.fixture(scope="module")
def client():
    initialize_database()
    seed_sample_data()
    with get_db_connection(commit=True) as conn:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT id FROM departments WHERE code = 'CSE'")
        cse_id = cur.fetchone()["id"]
        for usn, name, email in [
            ("1VI23CS091", "Aarav Sharma", "aarav.latex@gecm.edu.in"),
            ("1VI23CS092", "Priya Nair", "priya.latex@gecm.edu.in"),
        ]:
            cur.execute("SELECT id FROM users WHERE username = %s", (usn,))
            if not cur.fetchone():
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
                    INSERT INTO students (user_id, usn, full_name, parent_name, parent_rel, email, mobile, department_id, semester, academic_year, college_name, admission_year)
                    VALUES (%s, %s, %s, 'Ramesh Sharma', 'S/o', %s, '9876543210', %s, 6, '2025-26', %s, 2023)
                    """,
                    (uid, usn, name, email, cse_id, Config.COLLEGE_NAME),
                )
                sid = cur.lastrowid
                cur.execute(
                    """
                    INSERT IGNORE INTO academic_records (student_id, semester, academic_year, sgpa, cgpa, credits_earned, result_status)
                    VALUES (%s, 6, '2025-26', 8.90, 8.75, 128, 'Pass')
                    """,
                    (sid,),
                )
        cur.close()

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c

    execute_write("DELETE FROM certificate_verifications WHERE issued_document_id IN (SELECT id FROM issued_documents WHERE student_id IN (SELECT id FROM students WHERE usn IN ('1VI23CS091', '1VI23CS092')))")
    execute_write("DELETE FROM issued_documents WHERE student_id IN (SELECT id FROM students WHERE usn IN ('1VI23CS091', '1VI23CS092'))")
    execute_write("DELETE FROM document_applications WHERE purpose LIKE 'LaTeX Sample%'")
    execute_write("DELETE FROM students WHERE usn IN ('1VI23CS091', '1VI23CS092')")
    execute_write("DELETE FROM users WHERE username IN ('1VI23CS091', '1VI23CS092')")


def _csrf(client, url):
    r = client.get(url)
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', r.get_data(as_text=True))
    return m.group(1)


def _login(client, route, username, password):
    tok = _csrf(client, route)
    return client.post(route, data={"csrf_token": tok, "username": username, "password": password}, follow_redirects=True)


def test_escape_latex():
    assert escape_latex("A&B") == r"A\&B"
    assert escape_latex("R_S") == r"R\_S"
    assert escape_latex("50%") == r"50\%"
    assert escape_latex("$100 #1 {ok}") == r"\$100 \#1 \{ok\}"
    assert escape_latex("a\\b~c^d") == r"a\textbackslash{}b\textasciitilde{}c\textasciicircum{}d"


def test_four_document_types_pdf_download_rbac_and_tamper(client):
    from services.rate_limiter import reset_rate_limits
    reset_rate_limits()

    os.makedirs("docs/samples", exist_ok=True)
    doc_codes = ["BONAFIDE", "STUDY", "TRANSFER", "MARKS_CARD"]
    sample_names = {
        "BONAFIDE": "bonafide_sample.pdf",
        "STUDY": "study_sample.pdf",
        "TRANSFER": "transfer_sample.pdf",
        "MARKS_CARD": "marks_sample.pdf",
    }

    for code in doc_codes:
        reset_rate_limits()
        _login(client, "/login/student", "1VI23CS091", "Student@123")
        dt = query_one("SELECT id FROM document_types WHERE code = %s", (code,))
        purpose = f"LaTeX Sample {code} {secrets.token_hex(2)}"
        tok = _csrf(client, "/student/apply")
        data = {"csrf_token": tok, "document_type_id": dt["id"], "purpose": purpose}
        if code == "TRANSFER":
            import io
            data["supporting_doc"] = (io.BytesIO(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"), "nodues.pdf")
        client.post("/student/apply", data=data, content_type="multipart/form-data", follow_redirects=True)
        app_row = query_one("SELECT id FROM document_applications WHERE purpose = %s", (purpose,))
        app_id = app_row["id"]

        # Download must be blocked (403) before Principal approval
        assert client.get(f"/api/documents/{app_id}/download").status_code == 403
        client.get("/logout", follow_redirects=True)

        # HOD approves
        _login(client, "/login/hod", "hod_cse", "Hod@123")
        tok_h = _csrf(client, f"/hod/applications/{app_id}")
        client.post(f"/hod/applications/{app_id}", data={"csrf_token": tok_h, "decision": "approved", "remarks": "Verified"}, follow_redirects=True)
        client.get("/logout", follow_redirects=True)

        # Principal first approves -> forwarded to Admin Office
        _login(client, "/login/principal", "principal", "Principal@123")
        tok_p = _csrf(client, f"/principal/applications/{app_id}")
        client.post(f"/principal/applications/{app_id}", data={"csrf_token": tok_p, "decision": "approved", "remarks": "First approval"}, follow_redirects=True)
        client.get("/logout", follow_redirects=True)

        # Principal cannot skip Admin verification
        _login(client, "/login/principal", "principal", "Principal@123")
        tok_skip = _csrf(client, f"/principal/applications/{app_id}")
        r_skip = client.post(
            f"/principal/applications/{app_id}",
            data={"csrf_token": tok_skip, "stage": "final_verification", "decision": "verified", "remarks": "Skip test"},
            follow_redirects=True,
        )
        assert b"ADMIN_VERIFIED" in r_skip.data
        client.get("/logout", follow_redirects=True)

        # Admin Office verifies & forwards to Principal
        _login(client, "/login/admin", "admin", "Admin@123")
        tok_a = _csrf(client, f"/admin/documents/{app_id}")
        client.post(f"/admin/documents/{app_id}", data={"csrf_token": tok_a, "decision": "verified", "remarks": "Records verified"}, follow_redirects=True)
        client.get("/logout", follow_redirects=True)

        # Principal performs Final Digital Verification -> issues PDF
        _login(client, "/login/principal", "principal", "Principal@123")
        tok_pf = _csrf(client, f"/principal/applications/{app_id}")
        client.post(
            f"/principal/applications/{app_id}",
            data={"csrf_token": tok_pf, "stage": "final_verification", "decision": "verified", "remarks": "Digitally verified"},
            follow_redirects=True,
        )
        client.get("/logout", follow_redirects=True)

        issued = query_one("SELECT file_path, verification_id FROM issued_documents WHERE application_id = %s", (app_id,))
        assert issued is not None
        pdf_abs = os.path.join(Config.GENERATED_DOCUMENTS_FOLDER, issued["file_path"])
        assert os.path.exists(pdf_abs) and os.path.getsize(pdf_abs) > 500
        shutil.copy2(pdf_abs, os.path.join("docs/samples", sample_names[code]))

        # Owner student can download (200)
        _login(client, "/login/student", "1VI23CS091", "Student@123")
        assert client.get(f"/api/documents/{app_id}/download").status_code == 200
        client.get("/logout", follow_redirects=True)

        # Another student gets 403
        _login(client, "/login/student", "1VI23CS092", "Student@123")
        assert client.get(f"/api/documents/{app_id}/download").status_code == 403
        client.get("/logout", follow_redirects=True)

        # Public /verify/<VerifyID> returns VALID then INVALID if tampered
        r_ok = client.get(f"/verify/{issued['verification_id']}")
        assert b"CRYPTOGRAPHICALLY VERIFIED" in r_ok.data

        execute_write("UPDATE certificate_verifications SET sha256_hash = %s WHERE verification_id = %s", ("F" * 64, issued["verification_id"]))
        r_bad = client.get(f"/verify/{issued['verification_id']}")
        assert b"Integrity Mismatch" in r_bad.data
    reset_rate_limits()
