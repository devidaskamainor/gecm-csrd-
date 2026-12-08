import concurrent.futures
from datetime import date, timedelta
import pytest

from app import create_app
from config import Config
from database.db_connection import get_db_connection, query_one, execute_write
from database.migrate import run_migrations
from database.seed import initialize_database, seed_sample_data
from services.otp_service import send_registration_otp, verify_registration_otp
from services.rate_limiter import reset_rate_limits
from services.validators import (
    validate_usn,
    parse_usn,
    validate_title,
    validate_person_name,
    validate_email,
    validate_mobile,
    validate_dob,
    validate_academic_fields,
    validate_password_strength,
)


TEST_REG_USN = "4HG24CS088"
TEST_REG_EMAIL = "devidas.reg88@gmail.com"
TEST_REG_MOBILE = "9876508888"


@pytest.fixture(scope="module")
def reg_app():
    initialize_database()
    seed_sample_data()
    run_migrations()
    app = create_app()
    app.config["TESTING"] = True
    yield app

    with get_db_connection(commit=True) as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM registration_otps WHERE target IN (%s, %s)", (TEST_REG_EMAIL, TEST_REG_MOBILE))
        cur.execute("DELETE FROM academic_records WHERE student_id IN (SELECT id FROM students WHERE usn = %s)", (TEST_REG_USN,))
        cur.execute("DELETE FROM audit_logs WHERE actor_id IN (SELECT id FROM users WHERE username = %s)", (TEST_REG_USN,))
        cur.execute("DELETE FROM students WHERE usn = %s", (TEST_REG_USN,))
        cur.execute("DELETE FROM users WHERE username = %s", (TEST_REG_USN,))


@pytest.fixture(autouse=True)
def _clean_limits():
    reset_rate_limits()
    execute_write("DELETE FROM registration_otps WHERE target IN (%s, %s)", (TEST_REG_EMAIL, TEST_REG_MOBILE))


def _csrf(client, path="/register"):
    r = client.get(path)
    html = r.get_data(as_text=True)
    m = 'meta name="csrf-token" content="'
    idx = html.find(m)
    assert idx != -1
    s = idx + len(m)
    return html[s : html.find('"', s)]


def test_usn_strict_validation():
    assert validate_usn("4HG24CS013") == (True, "4HG24CS013")
    assert validate_usn("4HG24EC045") == (True, "4HG24EC045")
    assert validate_usn("4HG24ME001") == (True, "4HG24ME001")
    assert validate_usn("4hg24cs013") == (True, "4HG24CS013")
    assert validate_usn("4RV24CS013")[0] is False
    assert validate_usn("12145236")[0] is False
    assert validate_usn("DEVIDAS")[0] is False
    assert validate_usn("4HG24CS01")[0] is False
    assert validate_usn("4HG24CS0134")[0] is False
    assert validate_usn("4HG@4CS013")[0] is False
    assert validate_usn("")[0] is False
    assert validate_usn("4HG 24CS013")[0] is False

    parsed = parse_usn("4hg24cs013")
    assert parsed == {
        "usn": "4HG24CS013",
        "region_code": "4",
        "college_code": "HG",
        "admission_year": "24",
        "branch_code": "CS",
        "roll_number": "013",
    }
    assert parse_usn("4RV24CS013") is None


def test_student_and_parent_name_validation():
    assert validate_title("Mr.") == (True, "Mr.")
    assert validate_title("InvalidTitle")[0] is False

    assert validate_person_name("Devidas") == (True, "Devidas")
    assert validate_person_name("  Rahul   Kumar ") == (True, "Rahul Kumar")
    assert validate_person_name("Priya Sharma") == (True, "Priya Sharma")
    assert validate_person_name("Mohammed Arif") == (True, "Mohammed Arif")
    assert validate_person_name("Devidas123")[0] is False
    assert validate_person_name("12145236")[0] is False
    assert validate_person_name("@Devidas")[0] is False

    assert validate_person_name("Manjunath N", "Parent / Guardian Name")[0] is True
    assert validate_person_name("Manjunath123", "Parent / Guardian Name")[0] is False


def test_email_mobile_dob_academic_and_password_validators():
    assert validate_email("User.Test@Gmail.com", check_mx=False) == (True, "user.test@gmail.com")
    assert validate_email("invalid-email", check_mx=False)[0] is False
    assert validate_email("user@mailinator.com", check_mx=False)[0] is False

    assert validate_mobile("9876543211") == (True, "9876543211")
    assert validate_mobile("+919876543211") == (True, "9876543211")
    assert validate_mobile("98765")[0] is False
    assert validate_mobile("98765abc10")[0] is False

    future_dob = (date.today() + timedelta(days=5)).isoformat()
    underage_dob = (date.today() - timedelta(days=365 * 10)).isoformat()
    valid_dob = (date.today() - timedelta(days=365 * 20)).isoformat()
    assert validate_dob(future_dob)[0] is False
    assert validate_dob(underage_dob)[0] is False
    assert validate_dob(valid_dob)[0] is True

    assert validate_academic_fields(1, 5, "2025-26", 2024, {1, 2})[0] is True
    assert validate_academic_fields(1, 5, "2025-26", 2027, {1, 2})[0] is False
    assert validate_academic_fields(999, 5, "2025-26", 2024, {1, 2})[0] is False

    assert validate_password_strength("Strong@2026")[0] is True
    assert validate_password_strength("short@1")[0] is False
    assert validate_password_strength("Password123")[0] is False  # missing special char
    assert validate_password_strength("password123")[0] is False


def test_email_and_mobile_otp_lifecycle(reg_app, monkeypatch):
    # Email OTP with mocked SMTP dispatch capturing OTP
    captured = {}
    monkeypatch.setattr("services.otp_service.is_smtp_configured", lambda: True)

    def _fake_send_email(to_addr, subj, body):
        for token in body.split():
            if token.isdigit() and len(token) == 6:
                captured["email_otp"] = token
        return True, None

    monkeypatch.setattr("services.otp_service.send_email", _fake_send_email)

    ok, msg, code = send_registration_otp("email", TEST_REG_EMAIL)
    assert ok and code == 200 and len(captured["email_otp"]) == 6

    # Cooldown prevents immediate resend
    ok_cool, _, code_cool = send_registration_otp("email", TEST_REG_EMAIL)
    assert not ok_cool and code_cool == 429

    # Wrong OTP fails
    ok_bad, _, _ = verify_registration_otp("email", TEST_REG_EMAIL, "000000")
    assert not ok_bad

    # Correct OTP succeeds, reuse fails
    ok_good, _, _ = verify_registration_otp("email", TEST_REG_EMAIL, captured["email_otp"])
    assert ok_good
    ok_reuse, _, _ = verify_registration_otp("email", TEST_REG_EMAIL, captured["email_otp"])
    assert not ok_reuse

    # Expired OTP rejected
    execute_write("UPDATE registration_otps SET verified_at = NULL, expires_at = NOW() - INTERVAL 1 MINUTE WHERE target = %s", (TEST_REG_EMAIL,))
    ok_exp, msg_exp, _ = verify_registration_otp("email", TEST_REG_EMAIL, captured["email_otp"])
    assert not ok_exp and "expired" in msg_exp.lower()

    # Mobile SMS OTP unconfigured returns 503
    monkeypatch.setattr(Config, "SMS_PROVIDER", "none")
    ok_sms_off, _, code_off = send_registration_otp("mobile", TEST_REG_MOBILE)
    assert not ok_sms_off and code_off == 503

    # Mobile SMS OTP configured (mocked provider)
    monkeypatch.setattr(Config, "SMS_PROVIDER", "webhook")
    monkeypatch.setattr(Config, "SMS_API_KEY", "test-sms-key")
    monkeypatch.setattr(Config, "SMS_API_URL", "https://sms.example/send")

    def _fake_sms(mob, body):
        for token in body.replace(".", " ").split():
            if token.isdigit() and len(token) == 6:
                captured["mobile_otp"] = token
        return True, None

    monkeypatch.setattr("services.otp_service._send_sms_via_provider", _fake_sms)
    ok_m, _, code_m = send_registration_otp("mobile", TEST_REG_MOBILE)
    assert ok_m and code_m == 200
    assert verify_registration_otp("mobile", TEST_REG_MOBILE, "000000")[0] is False
    assert verify_registration_otp("mobile", TEST_REG_MOBILE, captured["mobile_otp"])[0] is True


def test_registration_end_to_end_and_direct_api_bypass_blocks(reg_app, monkeypatch):
    client = reg_app.test_client()
    monkeypatch.setattr("routes.auth_routes.is_smtp_configured", lambda: True)
    monkeypatch.setattr("routes.auth_routes.is_sms_configured", lambda: False)
    monkeypatch.setattr("services.otp_service.is_smtp_configured", lambda: True)
    monkeypatch.setattr("services.validators.Config.EMAIL_CHECK_MX", False)

    captured = {}
    monkeypatch.setattr(
        "services.otp_service.send_email",
        lambda to, sub, body: (captured.update({"otp": [w for w in body.split() if w.isdigit() and len(w) == 6][0]}) or True, None),
    )

    csrf = _csrf(client, "/register")

    # 1. Direct POST without OTP or consent must fail
    r_no_consent = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "usn": TEST_REG_USN,
            "title": "Mr.",
            "full_name": "Devidas K",
            "parent_rel": "S/o",
            "parent_name": "Narayan K",
            "email": TEST_REG_EMAIL,
            "mobile": TEST_REG_MOBILE,
            "department_id": 1,
            "semester": 5,
            "academic_year": "2025-26",
            "admission_year": 2024,
            "password": "Password@2026",
            "confirm_password": "Password@2026",
        },
        follow_redirects=True,
    )
    assert b"Terms &amp; Conditions" in r_no_consent.data or b"Terms & Conditions" in r_no_consent.data

    # 2. Send & verify Email OTP via API
    r_send = client.post("/api/register/email-otp/send", json={"email": TEST_REG_EMAIL}, headers={"X-CSRFToken": csrf})
    assert r_send.status_code == 200
    r_ver = client.post(
        "/api/register/email-otp/verify",
        json={"email": TEST_REG_EMAIL, "otp": captured["otp"]},
        headers={"X-CSRFToken": csrf},
    )
    assert r_ver.status_code == 200

    # 3. Complete valid registration
    r_ok = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "usn": TEST_REG_USN.lower(),
            "title": "Mr.",
            "full_name": "Devidas K",
            "parent_rel": "S/o",
            "parent_name": "Narayan K",
            "email": TEST_REG_EMAIL,
            "mobile": f"+91{TEST_REG_MOBILE}",
            "department_id": 1,
            "semester": 5,
            "academic_year": "2025-26",
            "admission_year": 2024,
            "dob": "2004-05-10",
            "gender": "Male",
            "password": "Password@2026",
            "confirm_password": "Password@2026",
            "agree_terms": "yes",
            "agree_privacy": "yes",
        },
        follow_redirects=True,
    )
    assert b"Registration successful" in r_ok.data

    stu = query_one("SELECT title, full_name, parent_name, mobile, terms_accepted_at, policy_version FROM students WHERE usn = %s", (TEST_REG_USN,))
    assert stu is not None
    assert stu["title"] == "Mr."
    assert stu["mobile"] == TEST_REG_MOBILE
    assert stu["terms_accepted_at"] is not None
    assert stu["policy_version"] == Config.POLICY_VERSION

    # 4. Duplicate USN check via API returns 409; invalid non-4HG USN returns 400
    r_dup = client.post("/api/register/check-usn", json={"usn": TEST_REG_USN}, headers={"X-CSRFToken": csrf})
    assert r_dup.status_code == 409

    r_bad_usn = client.post("/api/register/check-usn", json={"usn": "4RV24CS013"}, headers={"X-CSRFToken": csrf})
    assert r_bad_usn.status_code == 400

    # 5. Registered student can log in
    csrf_login = _csrf(client, "/login/student")
    r_login = client.post(
        "/login/student",
        data={"csrf_token": csrf_login, "username": TEST_REG_USN, "password": "Password@2026"},
        follow_redirects=True,
    )
    assert r_login.status_code == 200 and b"Devidas K" in r_login.data


def test_concurrent_duplicate_usn_registration(reg_app, monkeypatch):
    monkeypatch.setattr("routes.auth_routes.is_smtp_configured", lambda: False)
    monkeypatch.setattr("routes.auth_routes.is_sms_configured", lambda: False)
    monkeypatch.setattr("services.validators.Config.EMAIL_CHECK_MX", False)

    conc_usn = "4HG24CS089"
    execute_write("DELETE FROM academic_records WHERE student_id IN (SELECT id FROM students WHERE usn = %s)", (conc_usn,))
    execute_write("DELETE FROM students WHERE usn = %s", (conc_usn,))
    execute_write("DELETE FROM users WHERE username = %s", (conc_usn,))

    def _submit_one(idx):
        c = reg_app.test_client()
        csrf = _csrf(c, "/register")
        return c.post(
            "/register",
            data={
                "csrf_token": csrf,
                "usn": conc_usn,
                "title": "Mr.",
                "full_name": "Concurrent User",
                "parent_rel": "S/o",
                "parent_name": "Parent Conc",
                "email": f"conc{idx}@gecm.edu.in",
                "mobile": f"987650890{idx}",
                "department_id": 1,
                "semester": 5,
                "academic_year": "2025-26",
                "admission_year": 2024,
                "password": "Password@2026",
                "confirm_password": "Password@2026",
                "agree_terms": "yes",
                "agree_privacy": "yes",
            },
            follow_redirects=False,
        ).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_submit_one, 1)
        f2 = pool.submit(_submit_one, 2)
        codes = [f1.result(), f2.result()]

    # Exactly one succeeds with redirect (302); the second is rejected cleanly (200 re-render)
    assert codes.count(302) == 1
    assert 500 not in codes

    execute_write("DELETE FROM academic_records WHERE student_id IN (SELECT id FROM students WHERE usn = %s)", (conc_usn,))
    execute_write("DELETE FROM audit_logs WHERE actor_id IN (SELECT id FROM users WHERE username = %s)", (conc_usn,))
    execute_write("DELETE FROM students WHERE usn = %s", (conc_usn,))
    execute_write("DELETE FROM users WHERE username = %s", (conc_usn,))
