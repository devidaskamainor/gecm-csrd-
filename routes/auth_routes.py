import base64
import io
import secrets
import time
from datetime import datetime, timedelta
import mysql.connector
import qrcode
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from config import Config
from database.db_connection import get_db_connection, query_one, query_all, execute_write
from services.audit_service import record_audit_log as log_audit
from services.email_service import send_email, is_smtp_configured
from services.logger import log_auth_failure, log_security_event, get_logger
from services.otp_service import (
    is_sms_configured,
    send_registration_otp,
    verify_registration_otp,
    is_target_otp_verified,
    consume_target_otp,
)
from services.rate_limiter import rate_limit
from services.security import (
    login_required,
    hash_password,
    verify_password,
    needs_password_rehash,
    generate_totp_secret,
    encrypt_totp_secret,
    decrypt_totp_secret,
    verify_totp_code,
    get_totp_provisioning_uri,
    generate_recovery_codes,
    verify_and_consume_recovery_code,
)
from services.validators import (
    ALLOWED_PARENT_RELS,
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

auth_bp = Blueprint("auth", __name__)

ROLE_DASHBOARDS = {
    "student": "student.dashboard",
    "hod": "hod.dashboard",
    "principal": "principal.dashboard",
    "admin": "admin.dashboard",
}


@auth_bp.route("/redirect-portal")
def redirect_by_role():
    role = session.get("role")
    if role in ROLE_DASHBOARDS:
        return redirect(url_for(ROLE_DASHBOARDS[role]))
    return redirect(url_for("public.home"))


@auth_bp.route("/login")
def login_selector():
    if "user_id" in session:
        return redirect(url_for("auth.redirect_by_role"))
    return render_template("auth/login_selector.html")


def _complete_login_session(user, login_ip):
    prev_at = str(user["last_login_at"]) if user.get("last_login_at") else None
    prev_ip = user.get("last_login_ip")
    sess_ver = int(user.get("session_version") or 1)

    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["full_name"] = user["full_name"]
    session["role"] = user["role"]
    session["department_id"] = user["department_id"]
    session["dept_name"] = user.get("dept_name")
    session["email_verified"] = bool(user.get("email_verified", 1))
    session["onboarding_completed"] = bool(user.get("onboarding_completed", 0))
    session["prev_login_at"] = prev_at
    session["prev_login_ip"] = prev_ip
    session["current_login_ip"] = login_ip
    session["session_version"] = sess_ver
    session["last_activity_ts"] = int(time.time())

    execute_write(
        "UPDATE users SET last_login_at = NOW(), last_login_ip = %s, failed_login_attempts = 0, locked_until = NULL WHERE id = %s",
        (login_ip, user["id"]),
    )
    log_audit(user["id"], user["role"], "LOGIN_SUCCESS", details="Authenticated session established")


def _handle_role_login(expected_role, template_name, portal_title):
    if "user_id" in session:
        if session.get("role") == expected_role:
            return redirect(url_for(ROLE_DASHBOARDS[expected_role]))
        flash("You are logged into another portal. Please log out first to switch roles.", "warning")
        return redirect(url_for("auth.redirect_by_role"))

    if request.method == "POST":
        identifier = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not identifier or not password:
            flash("Username/USN and password are required.", "danger")
            return render_template(template_name, portal_title=portal_title, role=expected_role)

        if expected_role == "student":
            identifier = identifier.upper()

        user = query_one(
            """
            SELECT u.*, d.name AS dept_name, d.code AS dept_code
            FROM users u
            LEFT JOIN departments d ON d.id = u.department_id
            WHERE (u.username = %s OR u.email = %s) AND u.role = %s
            """,
            (identifier, identifier, expected_role),
        )

        if not user or not user["is_active"] or user.get("deleted_at") is not None:
            log_auth_failure(expected_role, identifier, request.remote_addr, "invalid_or_inactive")
            flash("Invalid credentials for this portal.", "danger")
            return render_template(template_name, portal_title=portal_title, role=expected_role)

        if user.get("locked_until") and user["locked_until"] > datetime.now():
            log_auth_failure(expected_role, identifier, request.remote_addr, "account_locked")
            flash("Account temporarily locked due to repeated failed attempts. Please try again later or reset your password.", "danger")
            return render_template(template_name, portal_title=portal_title, role=expected_role)

        if not verify_password(user["password_hash"], password):
            attempts = int(user.get("failed_login_attempts") or 0) + 1
            if attempts >= Config.ACCOUNT_LOCKOUT_THRESHOLD:
                lock_until = datetime.now() + timedelta(minutes=Config.ACCOUNT_LOCKOUT_MINUTES)
                execute_write(
                    "UPDATE users SET failed_login_attempts = %s, locked_until = %s WHERE id = %s",
                    (attempts, lock_until, user["id"]),
                )
                log_security_event("account_locked", f"role={expected_role} user_id={user['id']}", request.remote_addr)
            else:
                execute_write(
                    "UPDATE users SET failed_login_attempts = %s WHERE id = %s",
                    (attempts, user["id"]),
                )
            log_auth_failure(expected_role, identifier, request.remote_addr, "wrong_password")
            flash("Invalid credentials for this portal.", "danger")
            return render_template(template_name, portal_title=portal_title, role=expected_role)

        # Transparently upgrade legacy hashes to Argon2id on successful login
        if needs_password_rehash(user["password_hash"]):
            execute_write("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(password), user["id"]))

        login_ip = request.headers.get("X-Forwarded-For", request.remote_addr or "127.0.0.1").split(",")[0].strip()

        if user.get("totp_enabled"):
            session.clear()
            session["pending_2fa_user_id"] = user["id"]
            session["pending_2fa_role"] = user["role"]
            session["pending_2fa_ip"] = login_ip
            session["pending_2fa_ts"] = int(time.time())
            return redirect(url_for("auth.verify_2fa"))

        _complete_login_session(user, login_ip)
        flash(f"Welcome back, {user['full_name']}!", "success")
        return redirect(url_for(ROLE_DASHBOARDS[expected_role]))

    return render_template(template_name, portal_title=portal_title, role=expected_role)


@auth_bp.route("/login/2fa", methods=["GET", "POST"])
@rate_limit(scope="login_2fa", max_requests=10, window_seconds=300)
def verify_2fa():
    uid = session.get("pending_2fa_user_id")
    started = session.get("pending_2fa_ts", 0)
    if not uid or (int(time.time()) - int(started)) > 300:
        session.clear()
        flash("Two-factor authentication session expired. Please log in again.", "warning")
        return redirect(url_for("auth.login_selector"))

    if request.method == "POST":
        code = (request.form.get("totp_code") or "").strip()
        user = query_one(
            """
            SELECT u.*, d.name AS dept_name, d.code AS dept_code
            FROM users u
            LEFT JOIN departments d ON d.id = u.department_id
            WHERE u.id = %s AND u.is_active = 1 AND u.deleted_at IS NULL
            """,
            (uid,),
        )
        if not user or not user.get("totp_enabled"):
            session.clear()
            flash("Invalid 2FA session.", "danger")
            return redirect(url_for("auth.login_selector"))

        secret_b32 = decrypt_totp_secret(user.get("totp_secret_enc"))
        ok_totp = verify_totp_code(secret_b32, code)
        ok_rec = False
        if not ok_totp:
            ok_rec, updated_hashes = verify_and_consume_recovery_code(user.get("totp_recovery_hashes"), code)
            if ok_rec:
                execute_write("UPDATE users SET totp_recovery_hashes = %s WHERE id = %s", (updated_hashes, user["id"]))

        if not ok_totp and not ok_rec:
            log_auth_failure(user["role"], user["username"], request.remote_addr, "invalid_2fa_code")
            flash("Invalid authenticator or recovery code.", "danger")
            return render_template("auth/verify_2fa.html")

        login_ip = session.get("pending_2fa_ip") or request.remote_addr or "127.0.0.1"
        _complete_login_session(user, login_ip)
        flash(f"Welcome back, {user['full_name']}!", "success")
        return redirect(url_for(ROLE_DASHBOARDS[user["role"]]))

    return render_template("auth/verify_2fa.html")


@auth_bp.route("/login/student", methods=["GET", "POST"])
@rate_limit(scope="login_student")
def student_login():
    return _handle_role_login("student", "auth/role_login.html", "Student Portal Login")


@auth_bp.route("/login/hod", methods=["GET", "POST"])
@rate_limit(scope="login_hod")
def hod_login():
    return _handle_role_login("hod", "auth/role_login.html", "HOD Portal Login")


@auth_bp.route("/login/principal", methods=["GET", "POST"])
@rate_limit(scope="login_principal")
def principal_login():
    return _handle_role_login("principal", "auth/role_login.html", "Principal Portal Login")


@auth_bp.route("/login/admin", methods=["GET", "POST"])
@rate_limit(scope="login_admin")
def admin_login():
    return _handle_role_login("admin", "auth/role_login.html", "Admin Staff Portal Login")


@auth_bp.route("/api/register/check-usn", methods=["POST"])
@rate_limit(scope="reg_check_usn", max_requests=30, window_seconds=60)
def api_check_usn():
    payload = request.get_json(silent=True) or request.form.to_dict()
    ok_usn, usn_or_err = validate_usn(payload.get("usn"))
    if not ok_usn:
        return jsonify({"ok": False, "error": usn_or_err}), 400
    usn = usn_or_err
    exists = query_one("SELECT id FROM students WHERE usn = %s", (usn,)) or query_one(
        "SELECT id FROM users WHERE username = %s", (usn,)
    )
    if exists:
        return jsonify({"ok": False, "usn": usn, "available": False, "error": "This USN is already registered."}), 409
    return jsonify({
        "ok": True,
        "usn": usn,
        "available": True,
        "parsed": parse_usn(usn),
        "verification_note": "Format validated (not institution-verified — no external institutional roster connected).",
    }), 200


@auth_bp.route("/api/register/email-otp/send", methods=["POST"])
@rate_limit(scope="reg_email_otp", max_requests=10, window_seconds=300)
def api_send_email_otp():
    payload = request.get_json(silent=True) or request.form.to_dict()
    ok_em, email_or_err = validate_email(payload.get("email"))
    if not ok_em:
        return jsonify({"ok": False, "error": email_or_err}), 400
    email = email_or_err
    if query_one("SELECT id FROM users WHERE email = %s", (email,)) or query_one(
        "SELECT id FROM students WHERE email = %s", (email,)
    ):
        return jsonify({"ok": False, "error": "This email address is already registered."}), 409

    ok, msg, code = send_registration_otp("email", email)
    return jsonify({"ok": ok, "email": email, "message": msg if ok else None, "error": None if ok else msg}), code


@auth_bp.route("/api/register/email-otp/verify", methods=["POST"])
@rate_limit(scope="reg_email_verify", max_requests=15, window_seconds=300)
def api_verify_email_otp():
    payload = request.get_json(silent=True) or request.form.to_dict()
    ok_em, email_or_err = validate_email(payload.get("email"), check_mx=False)
    if not ok_em:
        return jsonify({"ok": False, "error": email_or_err}), 400
    email = email_or_err
    ok, msg, code = verify_registration_otp("email", email, payload.get("otp"))
    if ok:
        session["reg_verified_email"] = email
    return jsonify({"ok": ok, "email": email, "message": msg if ok else None, "error": None if ok else msg}), code


@auth_bp.route("/api/register/mobile-otp/send", methods=["POST"])
@rate_limit(scope="reg_mobile_otp", max_requests=10, window_seconds=300)
def api_send_mobile_otp():
    payload = request.get_json(silent=True) or request.form.to_dict()
    ok_mob, mob_or_err = validate_mobile(payload.get("mobile"))
    if not ok_mob:
        return jsonify({"ok": False, "error": mob_or_err}), 400
    mobile = mob_or_err
    if query_one("SELECT id FROM students WHERE mobile = %s", (mobile,)):
        return jsonify({"ok": False, "error": "This mobile number is already registered."}), 409

    ok, msg, code = send_registration_otp("mobile", mobile)
    return jsonify({
        "ok": ok,
        "mobile": mobile,
        "sms_configured": is_sms_configured(),
        "message": msg if ok else None,
        "error": None if ok else msg,
    }), code


@auth_bp.route("/api/register/mobile-otp/verify", methods=["POST"])
@rate_limit(scope="reg_mobile_verify", max_requests=15, window_seconds=300)
def api_verify_mobile_otp():
    payload = request.get_json(silent=True) or request.form.to_dict()
    ok_mob, mob_or_err = validate_mobile(payload.get("mobile"))
    if not ok_mob:
        return jsonify({"ok": False, "error": mob_or_err}), 400
    mobile = mob_or_err
    ok, msg, code = verify_registration_otp("mobile", mobile, payload.get("otp"))
    if ok:
        session["reg_verified_mobile"] = mobile
    return jsonify({"ok": ok, "mobile": mobile, "message": msg if ok else None, "error": None if ok else msg}), code


@auth_bp.route("/register", methods=["GET", "POST"])
@rate_limit(scope="register")
def register_student():
    departments = query_all("SELECT * FROM departments ORDER BY name ASC")
    valid_dept_ids = {int(d["id"]) for d in departments}
    smtp_ready = is_smtp_configured()
    sms_ready = is_sms_configured()

    def _render_reg(form_data=None):
        return render_template(
            "auth/register.html",
            departments=departments,
            form_data=form_data or {},
            smtp_configured=smtp_ready,
            sms_configured=sms_ready,
            policy_version=Config.POLICY_VERSION,
            min_age=Config.MIN_STUDENT_AGE_YEARS,
        )

    if request.method == "POST":
        ok_usn, usn_or_err = validate_usn(request.form.get("usn"))
        if not ok_usn:
            flash(usn_or_err, "danger")
            return _render_reg(request.form)
        usn = usn_or_err

        ok_title, title_or_err = validate_title(request.form.get("title"))
        if not ok_title:
            flash(title_or_err, "danger")
            return _render_reg(request.form)
        title = title_or_err

        ok_name, name_or_err = validate_person_name(request.form.get("full_name"), "Full Name")
        if not ok_name:
            flash(name_or_err, "danger")
            return _render_reg(request.form)
        full_name = name_or_err

        ok_pname, pname_or_err = validate_person_name(request.form.get("parent_name"), "Parent / Guardian Name")
        if not ok_pname:
            flash(pname_or_err, "danger")
            return _render_reg(request.form)
        parent_name = pname_or_err

        raw_parent_rel = (request.form.get("parent_rel") or "S/o").strip()
        if raw_parent_rel not in ALLOWED_PARENT_RELS:
            flash("Please select a valid parent/guardian relationship.", "danger")
            return _render_reg(request.form)
        parent_rel = raw_parent_rel

        ok_em, email_or_err = validate_email(request.form.get("email"))
        if not ok_em:
            flash(email_or_err, "danger")
            return _render_reg(request.form)
        email = email_or_err

        ok_mob, mob_or_err = validate_mobile(request.form.get("mobile"))
        if not ok_mob:
            flash(mob_or_err, "danger")
            return _render_reg(request.form)
        mobile = mob_or_err

        ok_acad, acad_or_err = validate_academic_fields(
            request.form.get("department_id", type=int),
            request.form.get("semester", type=int),
            request.form.get("academic_year"),
            request.form.get("admission_year", type=int),
            valid_dept_ids,
        )
        if not ok_acad:
            flash(acad_or_err, "danger")
            return _render_reg(request.form)
        department_id, semester, academic_year, admission_year = acad_or_err

        ok_dob, dob_or_err = validate_dob(request.form.get("dob"), required=False)
        if not ok_dob:
            flash(dob_or_err, "danger")
            return _render_reg(request.form)
        dob = dob_or_err

        gender = (request.form.get("gender") or "Other").strip()
        if gender not in {"Male", "Female", "Other"}:
            flash("Please select a valid gender option.", "danger")
            return _render_reg(request.form)
        address = (request.form.get("address") or "").strip()[:500]
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return _render_reg(request.form)

        ok_pw, pw_err = validate_password_strength(password)
        if not ok_pw:
            flash(pw_err, "danger")
            return _render_reg(request.form)

        agree_terms = request.form.get("agree_terms")
        agree_privacy = request.form.get("agree_privacy")
        if agree_terms != "yes" or agree_privacy != "yes":
            flash("You must accept both the Terms & Conditions and Privacy Policy to register.", "danger")
            return _render_reg(request.form)

        email_otp_ok = is_target_otp_verified("email", email)
        if smtp_ready and not email_otp_ok:
            flash("Please verify your email address via OTP before completing registration.", "danger")
            return _render_reg(request.form)

        mobile_otp_ok = is_target_otp_verified("mobile", mobile)
        if sms_ready and not mobile_otp_ok:
            flash("Please verify your mobile number via SMS OTP before completing registration.", "danger")
            return _render_reg(request.form)

        if (
            query_one("SELECT id FROM students WHERE usn = %s OR email = %s OR mobile = %s", (usn, email, mobile))
            or query_one("SELECT id FROM users WHERE username = %s OR email = %s", (usn, email))
        ):
            flash("A student with this USN, email, or mobile number is already registered.", "danger")
            return _render_reg(request.form)

        verif_token = None if email_otp_ok else secrets.token_urlsafe(24)
        verif_expires = None if email_otp_ok else (datetime.now() + timedelta(hours=24))
        email_verified_flag = 1 if email_otp_ok else 0
        mobile_verified_flag = 1 if mobile_otp_ok else 0

        try:
            with get_db_connection(commit=True) as conn:
                cursor = conn.cursor()
                try:
                    cursor.execute(
                        """
                        INSERT INTO users
                            (username, email, password_hash, role, full_name, department_id,
                             email_verified, email_verification_token, email_verification_expires_at,
                             onboarding_completed)
                        VALUES (%s, %s, %s, 'student', %s, %s, %s, %s, %s, 0)
                        """,
                        (
                            usn,
                            email,
                            hash_password(password),
                            full_name,
                            department_id,
                            email_verified_flag,
                            verif_token,
                            verif_expires,
                        ),
                    )
                    user_id = cursor.lastrowid
                    cursor.execute(
                        """
                        INSERT INTO students
                            (user_id, usn, full_name, title, parent_name, parent_rel, dob, gender, email, mobile,
                             mobile_verified, department_id, semester, academic_year, college_name, admission_year,
                             address, terms_accepted_at, policy_version)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), %s)
                        """,
                        (
                            user_id, usn, full_name, title, parent_name, parent_rel, dob, gender, email, mobile,
                            mobile_verified_flag, department_id, semester, academic_year, Config.COLLEGE_NAME,
                            admission_year, address, Config.POLICY_VERSION,
                        ),
                    )
                    student_id = cursor.lastrowid
                    cursor.execute(
                        """
                        INSERT INTO academic_records
                            (student_id, semester, academic_year, sgpa, cgpa, credits_earned, result_status)
                        VALUES (%s, %s, %s, 0.00, 0.00, 0, 'Pursuing')
                        """,
                        (student_id, semester, academic_year),
                    )
                finally:
                    cursor.close()
        except mysql.connector.IntegrityError:
            flash("Duplicate registration detected: USN or email already exists.", "danger")
            return _render_reg(request.form)

        if email_otp_ok:
            consume_target_otp("email", email)
        if mobile_otp_ok:
            consume_target_otp("mobile", mobile)
        session.pop("reg_verified_email", None)
        session.pop("reg_verified_mobile", None)

        log_audit(user_id, "student", "STUDENT_REGISTERED", details=f"Registered {usn} (policy v{Config.POLICY_VERSION})")

        if email_otp_ok:
            flash("Registration successful! Your email has been verified. You can now log in.", "success")
        else:
            verify_url = url_for("auth.verify_email", token=verif_token, _external=True)
            sent, _ = send_email(
                email,
                f"Verify your email - {Config.COLLEGE_CODE} Student Portal",
                f"Hello {full_name},\n\nPlease verify your email address by visiting:\n{verify_url}\n\nThis link expires in 24 hours.",
            )
            if sent:
                flash("Registration successful! A verification email has been sent to your registered email.", "success")
            else:
                flash(
                    f"Registration successful! Verify your email using this link (SMTP not configured): {verify_url}",
                    "info",
                )
        return redirect(url_for("auth.student_login"))

    return _render_reg()


@auth_bp.route("/verify-email/<token>")
def verify_email(token):
    user = query_one(
        """
        SELECT id, username, email, email_verified, email_verification_expires_at
        FROM users
        WHERE email_verification_token = %s AND is_active = 1
        """,
        (token,),
    )
    if not user:
        flash("Invalid or already used email verification link.", "danger")
        return redirect(url_for("auth.student_login"))

    if user["email_verification_expires_at"] and user["email_verification_expires_at"] < datetime.now():
        flash("Email verification link has expired. Please request a new one.", "warning")
        return redirect(url_for("auth.resend_verification"))

    execute_write(
        """
        UPDATE users
        SET email_verified = 1, email_verification_token = NULL, email_verification_expires_at = NULL
        WHERE id = %s
        """,
        (user["id"],),
    )
    if session.get("user_id") == user["id"]:
        session["email_verified"] = True

    flash("Email address verified successfully!", "success")
    return redirect(url_for("auth.redirect_by_role") if "user_id" in session else url_for("auth.student_login"))


@auth_bp.route("/resend-verification", methods=["GET", "POST"])
@rate_limit(scope="resend_verification", max_requests=5, window_seconds=300)
def resend_verification():
    demo_link = None
    if request.method == "POST":
        identifier = (request.form.get("identifier") or session.get("username") or "").strip()
        user = query_one(
            "SELECT id, email, full_name, email_verified FROM users WHERE (username = %s OR email = %s) AND is_active = 1",
            (identifier, identifier),
        )
        if user and not user["email_verified"]:
            token = secrets.token_urlsafe(24)
            expires = datetime.now() + timedelta(hours=24)
            execute_write(
                "UPDATE users SET email_verification_token = %s, email_verification_expires_at = %s WHERE id = %s",
                (token, expires, user["id"]),
            )
            verify_url = url_for("auth.verify_email", token=token, _external=True)
            sent, _ = send_email(
                user["email"],
                f"Verify your email - {Config.COLLEGE_CODE} Portal",
                f"Hello {user['full_name']},\n\nVerify your email here:\n{verify_url}\n\nValid for 24 hours.",
            )
            if sent:
                flash("Verification email sent! Please check your inbox.", "success")
            else:
                demo_link = verify_url
                flash("Verification link generated (SMTP not configured; link shown below).", "info")
        else:
            flash("If your account exists and is unverified, a verification link has been sent.", "info")

    return render_template(
        "auth/resend_verification.html",
        demo_link=demo_link,
        smtp_configured=is_smtp_configured(),
    )


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
@rate_limit(scope="forgot_password", max_requests=5, window_seconds=300)
def forgot_password():
    reset_link = None
    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        user = query_one(
            "SELECT id, username, email, full_name FROM users WHERE (username = %s OR email = %s) AND is_active = 1",
            (identifier, identifier),
        )
        if user:
            token = secrets.token_urlsafe(24)
            expires = datetime.now() + timedelta(minutes=30)
            execute_write(
                "UPDATE users SET reset_token = %s, reset_token_expires_at = %s WHERE id = %s",
                (token, expires, user["id"]),
            )
            link = url_for("auth.reset_password", token=token, _external=True)
            sent, _ = send_email(
                user["email"],
                f"Password Reset - {Config.COLLEGE_CODE} Portal",
                f"Hello {user['full_name']},\n\nReset your password within 30 minutes:\n{link}",
            )
            if sent:
                flash("Password reset instructions sent to your registered email.", "info")
            else:
                reset_link = link
                flash("Password reset link generated (valid for 30 minutes).", "info")
        else:
            flash("If an account matches that USN/email, a reset link has been generated.", "info")
    return render_template("auth/forgot_password.html", reset_link=reset_link)


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
@rate_limit(scope="reset_password", max_requests=10, window_seconds=300)
def reset_password(token):
    user = query_one(
        "SELECT id, username FROM users WHERE reset_token = %s AND reset_token_expires_at > NOW() AND is_active = 1",
        (token,),
    )
    if not user:
        flash("Invalid or expired password reset link.", "danger")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("auth/reset_password.html", token=token)

        ok_pw, pw_err = validate_password_strength(password)
        if not ok_pw:
            flash(pw_err, "danger")
            return render_template("auth/reset_password.html", token=token)

        execute_write(
            """
            UPDATE users
            SET password_hash = %s,
                reset_token = NULL,
                reset_token_expires_at = NULL,
                failed_login_attempts = 0,
                locked_until = NULL,
                session_version = session_version + 1
            WHERE id = %s
            """,
            (hash_password(password), user["id"]),
        )
        flash("Password has been reset successfully. Please log in.", "success")
        return redirect(url_for("auth.student_login"))

    return render_template("auth/reset_password.html", token=token)


@auth_bp.route("/account/settings")
@login_required
def account_settings():
    user = query_one(
        "SELECT id, username, email, role, full_name, email_verified, onboarding_completed, totp_enabled, created_at FROM users WHERE id = %s",
        (session["user_id"],),
    )
    pending_secret = session.get("pending_totp_secret")
    totp_qr_b64 = None
    if pending_secret and user and not user.get("totp_enabled"):
        uri = get_totp_provisioning_uri(pending_secret, user["username"])
        img = qrcode.make(uri)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        totp_qr_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    recovery_codes = session.pop("new_recovery_codes", None)
    return render_template(
        "auth/account_settings.html",
        user=user,
        pending_totp_secret=pending_secret,
        totp_qr_b64=totp_qr_b64,
        recovery_codes=recovery_codes,
    )


@auth_bp.route("/account/change-password", methods=["POST"])
@login_required
def change_password():
    current_pw = request.form.get("current_password") or ""
    new_pw = request.form.get("new_password") or ""
    confirm_pw = request.form.get("confirm_password") or ""

    user = query_one("SELECT id, username, role, password_hash FROM users WHERE id = %s AND is_active = 1", (session["user_id"],))
    if not user or not verify_password(user["password_hash"], current_pw):
        log_auth_failure(session.get("role"), session.get("username"), request.remote_addr, "change_pw_wrong_password")
        flash("Current password is incorrect.", "danger")
        return redirect(url_for("auth.account_settings"))

    if new_pw != confirm_pw:
        flash("New passwords do not match.", "danger")
        return redirect(url_for("auth.account_settings"))

    ok_pw, pw_err = validate_password_strength(new_pw)
    if not ok_pw:
        flash(pw_err, "danger")
        return redirect(url_for("auth.account_settings"))

    execute_write(
        "UPDATE users SET password_hash = %s, session_version = session_version + 1 WHERE id = %s",
        (hash_password(new_pw), user["id"]),
    )
    session["session_version"] = int(session.get("session_version", 1)) + 1
    log_audit(user["id"], user["role"], "PASSWORD_CHANGED", details="User changed password")
    flash("Password updated securely. Other active sessions have been invalidated.", "success")
    return redirect(url_for("auth.account_settings"))


@auth_bp.route("/account/2fa/setup", methods=["POST"])
@login_required
def setup_2fa():
    session["pending_totp_secret"] = generate_totp_secret()
    flash("Scan the QR code with your authenticator app and enter the 6-digit code + your password to enable 2FA.", "info")
    return redirect(url_for("auth.account_settings"))


@auth_bp.route("/account/2fa/enable", methods=["POST"])
@login_required
def enable_2fa():
    current_pw = request.form.get("current_password") or ""
    code = (request.form.get("totp_code") or "").strip()
    pending_secret = session.get("pending_totp_secret")

    if not pending_secret:
        flash("2FA setup session not found. Click 'Begin 2FA Setup' first.", "warning")
        return redirect(url_for("auth.account_settings"))

    user = query_one("SELECT id, username, role, password_hash FROM users WHERE id = %s AND is_active = 1", (session["user_id"],))
    if not user or not verify_password(user["password_hash"], current_pw):
        log_auth_failure(session.get("role"), session.get("username"), request.remote_addr, "2fa_enable_wrong_password")
        flash("Reauthentication failed: incorrect password.", "danger")
        return redirect(url_for("auth.account_settings"))

    if not verify_totp_code(pending_secret, code):
        flash("Invalid 6-digit authenticator code. Please try again.", "danger")
        return redirect(url_for("auth.account_settings"))

    rec_codes, rec_hashes_json = generate_recovery_codes(6)
    execute_write(
        """
        UPDATE users
        SET totp_enabled = 1, totp_secret_enc = %s, totp_recovery_hashes = %s, session_version = session_version + 1
        WHERE id = %s
        """,
        (encrypt_totp_secret(pending_secret), rec_hashes_json, user["id"]),
    )
    session.pop("pending_totp_secret", None)
    session["session_version"] = int(session.get("session_version", 1)) + 1
    session["new_recovery_codes"] = rec_codes
    log_audit(user["id"], user["role"], "2FA_ENABLED", details="TOTP 2FA enabled")
    flash("Two-Factor Authentication (2FA) enabled! Save your recovery codes shown below.", "success")
    return redirect(url_for("auth.account_settings"))


@auth_bp.route("/account/2fa/disable", methods=["POST"])
@login_required
def disable_2fa():
    current_pw = request.form.get("current_password") or ""
    user = query_one("SELECT id, username, role, password_hash FROM users WHERE id = %s AND is_active = 1", (session["user_id"],))
    if not user or not verify_password(user["password_hash"], current_pw):
        log_auth_failure(session.get("role"), session.get("username"), request.remote_addr, "2fa_disable_wrong_password")
        flash("Reauthentication failed: incorrect password.", "danger")
        return redirect(url_for("auth.account_settings"))

    execute_write(
        """
        UPDATE users
        SET totp_enabled = 0, totp_secret_enc = NULL, totp_recovery_hashes = NULL, session_version = session_version + 1
        WHERE id = %s
        """,
        (user["id"],),
    )
    session["session_version"] = int(session.get("session_version", 1)) + 1
    log_audit(user["id"], user["role"], "2FA_DISABLED", details="TOTP 2FA disabled")
    flash("Two-Factor Authentication (2FA) has been disabled.", "info")
    return redirect(url_for("auth.account_settings"))


@auth_bp.route("/account/delete", methods=["POST"])
@login_required
def delete_account():
    password = request.form.get("current_password") or ""
    confirm_box = request.form.get("confirm_delete")
    reason = (request.form.get("reason") or "User requested account deactivation").strip()[:250]

    if confirm_box != "yes":
        flash("Please confirm that you understand the account deactivation policy.", "danger")
        return redirect(url_for("auth.account_settings"))

    user = query_one("SELECT id, username, role, password_hash FROM users WHERE id = %s AND is_active = 1", (session["user_id"],))
    if not user or not verify_password(user["password_hash"], password):
        log_auth_failure(session.get("role"), session.get("username"), request.remote_addr, "delete_account_wrong_password")
        flash("Incorrect password. Account deactivation cancelled.", "danger")
        return redirect(url_for("auth.account_settings"))

    # Retention policy: deactivate login access & scramble credentials while preserving
    # academic_records, application_status_history, issued_documents, and certificate_verifications.
    scrambled_pw = hash_password(secrets.token_urlsafe(32))
    execute_write(
        """
        UPDATE users
        SET is_active = 0, deleted_at = NOW(), deletion_reason = %s,
            password_hash = %s, reset_token = NULL, email_verification_token = NULL,
            session_version = session_version + 1
        WHERE id = %s
        """,
        (reason, scrambled_pw, user["id"]),
    )
    get_logger().info("ACCOUNT_DEACTIVATED user_id=%s role=%s", user["id"], user["role"])
    session.clear()
    flash("Your portal login has been deactivated. Official academic & certificate records are retained per institutional policy.", "info")
    return redirect(url_for("public.home"))


@auth_bp.route("/onboarding/complete", methods=["POST"])
@login_required
def complete_onboarding():
    execute_write("UPDATE users SET onboarding_completed = 1 WHERE id = %s", (session["user_id"],))
    session["onboarding_completed"] = True
    return redirect(request.referrer or url_for("auth.redirect_by_role"))


@auth_bp.route("/onboarding/revisit", methods=["POST"])
@login_required
def revisit_onboarding():
    execute_write("UPDATE users SET onboarding_completed = 0 WHERE id = %s", (session["user_id"],))
    session["onboarding_completed"] = False
    return redirect(url_for("auth.redirect_by_role"))


@auth_bp.route("/session/ping", methods=["GET"])
@login_required
def session_ping():
    session.modified = True
    return {"ok": True}


@auth_bp.route("/logout", methods=["POST", "GET"])
def logout():
    session.clear()
    flash("You have been logged out securely.", "info")
    return redirect(url_for("public.home"))
