import csv
import io
import json
import os
import re
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, abort, send_file, jsonify, Response
from werkzeug.security import generate_password_hash
from config import Config
from database.db_connection import get_db_connection, query_one, query_all, execute_write
from services.application_service import get_application_detail
from services.approval_service import admin_verify_decide
from services.backup_service import create_database_backup, list_backups, verify_backup_integrity
from services.document_service import create_preview_pdf, issue_document
from services.security import role_required, safe_resolve_path, hash_password

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/api/analytics-data")
@role_required("admin", "principal")
def analytics_data_alias():
    return jsonify(get_institutional_analytics_payload())


def get_institutional_analytics_payload():
    totals = query_one(
        """
        SELECT
            COUNT(*) AS total_applications,
            SUM(CASE WHEN status = 'issued' THEN 1 ELSE 0 END) AS issued_certificates,
            SUM(CASE WHEN status IN ('submitted','hod_approved','principal_approved','returned_for_clarification') THEN 1 ELSE 0 END) AS pending_applications,
            SUM(CASE WHEN status IN ('hod_rejected','principal_rejected') THEN 1 ELSE 0 END) AS rejected_applications
        FROM document_applications
        """
    ) or {}
    total_apps = int(totals.get("total_applications") or 0)
    issued_cnt = int(totals.get("issued_certificates") or 0)
    pending_cnt = int(totals.get("pending_applications") or 0)
    approval_rate = round((issued_cnt / total_apps) * 100, 1) if total_apps > 0 else 0.0

    turnaround_row = query_one(
        """
        SELECT AVG(TIMESTAMPDIFF(SECOND, da.submitted_at, idocs.issued_at)) / 3600.0 AS avg_hours
        FROM issued_documents idocs
        JOIN document_applications da ON da.id = idocs.application_id
        """
    )
    avg_hours = round(float(turnaround_row["avg_hours"]), 1) if turnaround_row and turnaround_row.get("avg_hours") is not None else 0.0

    bottleneck_row = query_one(
        """
        SELECT COUNT(*) AS c
        FROM document_applications
        WHERE status IN ('submitted','hod_approved','principal_approved','returned_for_clarification')
          AND TIMESTAMPDIFF(HOUR, updated_at, NOW()) >= 24
        """
    )
    bottlenecks = int((bottleneck_row or {}).get("c") or 0)

    doc_rows = query_all(
        """
        SELECT dt.name, COUNT(da.id) AS cnt
        FROM document_types dt
        LEFT JOIN document_applications da ON da.document_type_id = dt.id
        GROUP BY dt.id, dt.name
        ORDER BY dt.id ASC
        """
    )

    dept_rows = query_all(
        """
        SELECT d.code,
               SUM(CASE WHEN da.status IN ('submitted','hod_approved','principal_approved','returned_for_clarification') THEN 1 ELSE 0 END) AS pending_cnt,
               SUM(CASE WHEN da.status = 'issued' THEN 1 ELSE 0 END) AS issued_cnt
        FROM departments d
        LEFT JOIN document_applications da ON da.department_id = d.id
        GROUP BY d.id, d.code
        ORDER BY d.code ASC
        """
    )

    monthly_rows = query_all(
        """
        SELECT DATE_FORMAT(issued_at, '%Y-%m') AS m_label, COUNT(*) AS cnt
        FROM issued_documents
        WHERE issued_at >= DATE_SUB(CURDATE(), INTERVAL 6 MONTH)
        GROUP BY DATE_FORMAT(issued_at, '%Y-%m')
        ORDER BY m_label ASC
        """
    )

    return {
        "kpis": {
            "total_applications": total_apps,
            "issued_certificates": issued_cnt,
            "pending_applications": pending_cnt,
            "avg_turnaround_hours": avg_hours,
            "approval_rate_pct": approval_rate,
            "pending_bottlenecks": bottlenecks,
        },
        "by_doc_type": {
            "labels": [r["name"] for r in doc_rows],
            "counts": [int(r["cnt"] or 0) for r in doc_rows],
        },
        "by_department": {
            "labels": [r["code"] for r in dept_rows],
            "pending": [int(r["pending_cnt"] or 0) for r in dept_rows],
            "issued": [int(r["issued_cnt"] or 0) for r in dept_rows],
        },
        "monthly_issuance": {
            "labels": [r["m_label"] for r in monthly_rows] or ["Current"],
            "counts": [int(r["cnt"] or 0) for r in monthly_rows] or [issued_cnt],
        },
    }


@admin_bp.route("/dashboard")
@role_required("admin")
def dashboard():
    stats = {
        "total_students": (query_one("SELECT COUNT(*) AS c FROM students") or {}).get("c", 0),
        "total_departments": (query_one("SELECT COUNT(*) AS c FROM departments") or {}).get("c", 0),
        "total_applications": (query_one("SELECT COUNT(*) AS c FROM document_applications") or {}).get("c", 0),
        "pending_applications": (query_one("SELECT COUNT(*) AS c FROM document_applications WHERE status IN ('submitted','returned_for_clarification')") or {}).get("c", 0),
        "hod_approved": (query_one("SELECT COUNT(*) AS c FROM document_applications WHERE status = 'hod_approved'") or {}).get("c", 0),
        "principal_approved": (query_one("SELECT COUNT(*) AS c FROM document_applications WHERE status = 'principal_approved'") or {}).get("c", 0),
        "rejected": (query_one("SELECT COUNT(*) AS c FROM document_applications WHERE status IN ('hod_rejected','principal_rejected')") or {}).get("c", 0),
        "issued_documents": (query_one("SELECT COUNT(*) AS c FROM issued_documents") or {}).get("c", 0),
    }

    dept_students = query_all(
        """
        SELECT d.code, d.name, COUNT(s.id) AS student_count
        FROM departments d
        LEFT JOIN students s ON s.department_id = d.id
        GROUP BY d.id, d.code, d.name
        ORDER BY d.code ASC
        """
    )

    sem_students = query_all(
        """
        SELECT semester, COUNT(*) AS student_count
        FROM students
        GROUP BY semester
        ORDER BY semester ASC
        """
    )

    doc_type_requests = query_all(
        """
        SELECT dt.name, COUNT(da.id) AS req_count
        FROM document_types dt
        LEFT JOIN document_applications da ON da.document_type_id = dt.id
        GROUP BY dt.id, dt.name
        ORDER BY dt.id ASC
        """
    )

    monthly_trends = query_all(
        """
        SELECT DATE_FORMAT(submitted_at, '%Y-%m') AS month_label, COUNT(*) AS total
        FROM document_applications
        GROUP BY DATE_FORMAT(submitted_at, '%Y-%m')
        ORDER BY month_label ASC
        LIMIT 12
        """
    )

    ready_to_issue = query_all(
        """
        SELECT da.*, dt.name AS doc_name, s.usn, s.full_name AS student_name, d.code AS dept_code
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN students s ON s.id = da.student_id
        JOIN departments d ON d.id = da.department_id
        WHERE da.status = 'principal_approved'
        ORDER BY da.updated_at ASC
        LIMIT 6
        """
    )

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        dept_students=dept_students,
        sem_students=sem_students,
        doc_type_requests=doc_type_requests,
        monthly_trends=monthly_trends,
        ready_to_issue=ready_to_issue,
    )


@admin_bp.route("/students")
@role_required("admin")
def students():
    search = (request.args.get("search") or "").strip()
    dept_id = request.args.get("department_id", type=int)
    semester = request.args.get("semester", type=int)

    sql = """
        SELECT s.*, d.code AS dept_code, d.name AS dept_name
        FROM students s
        JOIN departments d ON d.id = s.department_id
        WHERE 1=1
    """
    params = []
    if search:
        sql += " AND (s.usn LIKE %s OR s.full_name LIKE %s OR s.email LIKE %s)"
        like = f"%{search}%"
        params.extend([like, like, like])
    if dept_id:
        sql += " AND s.department_id = %s"
        params.append(dept_id)
    if semester:
        sql += " AND s.semester = %s"
        params.append(semester)

    sql += " ORDER BY s.usn ASC"
    student_list = query_all(sql, tuple(params))
    departments = query_all("SELECT * FROM departments ORDER BY name ASC")

    return render_template(
        "admin/students.html",
        students=student_list,
        departments=departments,
        search=search,
        dept_id=dept_id,
        semester=semester,
    )


@admin_bp.route("/students/add", methods=["GET", "POST"])
@role_required("admin")
def add_student():
    departments = query_all("SELECT * FROM departments ORDER BY name ASC")
    if request.method == "POST":
        usn = (request.form.get("usn") or "").strip().upper()
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        mobile = (request.form.get("mobile") or "").strip()
        department_id = request.form.get("department_id", type=int)
        semester = request.form.get("semester", type=int) or 1
        academic_year = (request.form.get("academic_year") or "2025-26").strip()
        admission_year = request.form.get("admission_year", type=int) or 2023
        dob = request.form.get("dob") or None
        gender = request.form.get("gender") or "Other"
        address = (request.form.get("address") or "").strip()
        sgpa = request.form.get("sgpa", type=float) or 0.0
        cgpa = request.form.get("cgpa", type=float) or 0.0
        credits_earned = request.form.get("credits_earned", type=int) or 0

        if not usn or not full_name or not email or not mobile or not department_id:
            flash("USN, Name, Email, Mobile, and Department are required.", "danger")
            return render_template("admin/student_form.html", departments=departments, student=None)

        if query_one("SELECT id FROM students WHERE usn = %s", (usn,)):
            flash(f"Duplicate USN rejected: {usn} already exists.", "danger")
            return render_template("admin/student_form.html", departments=departments, student=None)

        with get_db_connection(commit=True) as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    INSERT INTO users (username, email, password_hash, role, full_name, department_id)
                    VALUES (%s, %s, %s, 'student', %s, %s)
                    """,
                    (usn, email, generate_password_hash("Student@123"), full_name, department_id),
                )
                user_id = cursor.lastrowid
                cursor.execute(
                    """
                    INSERT INTO students
                        (user_id, usn, full_name, dob, gender, email, mobile, department_id,
                         semester, academic_year, college_name, admission_year, address)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        user_id, usn, full_name, dob, gender, email, mobile, department_id,
                        semester, academic_year, Config.COLLEGE_NAME, admission_year, address,
                    ),
                )
                student_id = cursor.lastrowid
                cursor.execute(
                    """
                    INSERT INTO academic_records
                        (student_id, semester, academic_year, sgpa, cgpa, credits_earned, result_status)
                    VALUES (%s, %s, %s, %s, %s, %s, 'Pursuing')
                    """,
                    (student_id, semester, academic_year, sgpa, cgpa, credits_earned),
                )
            finally:
                cursor.close()

        flash(f"Student {full_name} ({usn}) added successfully. Default password: Student@123", "success")
        return redirect(url_for("admin.students"))

    return render_template("admin/student_form.html", departments=departments, student=None)


@admin_bp.route("/students/<int:student_id>", methods=["GET", "POST"])
@role_required("admin")
def edit_student(student_id):
    student = query_one(
        """
        SELECT s.*, d.code AS dept_code, d.name AS dept_name
        FROM students s
        JOIN departments d ON d.id = s.department_id
        WHERE s.id = %s
        """,
        (student_id,),
    )
    if not student:
        abort(404)

    departments = query_all("SELECT * FROM departments ORDER BY name ASC")
    academic_records = query_all(
        "SELECT * FROM academic_records WHERE student_id = %s ORDER BY semester ASC",
        (student_id,),
    )

    if request.method == "POST":
        action = request.form.get("action") or "update_profile"
        if action == "add_academic":
            sem = request.form.get("rec_semester", type=int)
            acad_year = (request.form.get("rec_academic_year") or student["academic_year"]).strip()
            sgpa = request.form.get("rec_sgpa", type=float) or 0.0
            cgpa = request.form.get("rec_cgpa", type=float) or 0.0
            credits = request.form.get("rec_credits", type=int) or 0
            res_status = request.form.get("rec_status") or "Pass"
            execute_write(
                """
                INSERT INTO academic_records (student_id, semester, academic_year, sgpa, cgpa, credits_earned, result_status)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    academic_year = VALUES(academic_year),
                    sgpa = VALUES(sgpa),
                    cgpa = VALUES(cgpa),
                    credits_earned = VALUES(credits_earned),
                    result_status = VALUES(result_status)
                """,
                (student_id, sem, acad_year, sgpa, cgpa, credits, res_status),
            )
            flash(f"Academic record for Semester {sem} saved.", "success")
            return redirect(url_for("admin.edit_student", student_id=student_id))

        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        mobile = (request.form.get("mobile") or "").strip()
        department_id = request.form.get("department_id", type=int)
        semester = request.form.get("semester", type=int) or student["semester"]
        academic_year = (request.form.get("academic_year") or student["academic_year"]).strip()
        admission_year = request.form.get("admission_year", type=int) or student["admission_year"]
        dob = request.form.get("dob") or None
        gender = request.form.get("gender") or student["gender"]
        address = (request.form.get("address") or "").strip()

        execute_write(
            """
            UPDATE students
            SET full_name=%s, dob=%s, gender=%s, email=%s, mobile=%s, department_id=%s,
                semester=%s, academic_year=%s, admission_year=%s, address=%s
            WHERE id=%s
            """,
            (
                full_name, dob, gender, email, mobile, department_id,
                semester, academic_year, admission_year, address, student_id,
            ),
        )
        if student["user_id"]:
            execute_write(
                "UPDATE users SET full_name=%s, email=%s, department_id=%s WHERE id=%s",
                (full_name, email, department_id, student["user_id"]),
            )
        flash("Student record updated.", "success")
        return redirect(url_for("admin.edit_student", student_id=student_id))

    return render_template(
        "admin/student_form.html",
        departments=departments,
        student=student,
        academic_records=academic_records,
    )


@admin_bp.route("/students/sample-csv")
@role_required("admin")
def download_sample_csv():
    sample = (
        "usn,full_name,email,branch,semester,admission_year,phone\n"
        "1VI23CS001,Aarav Gowda,aarav.cs23@gecm.ac.in,Computer Science & Engineering,5,2023,9845100101\n"
        "1VI23EC005,Rohan Hegde,rohan.ec23@gecm.ac.in,Electronics & Communication Engineering,5,2023,9845100105\n"
    )
    return Response(
        sample,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=gecm_students_sample.csv"},
    )


def _match_department(branch_text, dept_rows):
    b = (branch_text or "").strip().lower()
    if not b:
        return None
    for d in dept_rows:
        if d["code"].lower() == b or d["name"].lower() == b:
            return d
    for d in dept_rows:
        if b in d["name"].lower():
            return d
    return None


@admin_bp.route("/students/bulk-import", methods=["GET", "POST"])
@role_required("admin")
def bulk_import_students():
    vtu_re = re.compile(r"^[1-4][A-Z]{2}\d{2}[A-Z]{2}\d{3}$", re.IGNORECASE)
    email_re = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    phone_re = re.compile(r"^\d{10}$")

    if request.method == "POST":
        step = request.form.get("step") or "preview"
        if step == "confirm":
            raw_json = request.form.get("valid_rows_json") or "[]"
            try:
                rows_to_insert = json.loads(raw_json)
            except Exception:
                flash("Invalid import payload.", "danger")
                return redirect(url_for("admin.bulk_import_students"))

            inserted = 0
            default_hash = generate_password_hash("Gecm@2026")
            with get_db_connection(commit=True) as conn:
                cursor = conn.cursor()
                try:
                    for r in rows_to_insert:
                        cursor.execute("SELECT id FROM students WHERE usn = %s", (r["usn"],))
                        if cursor.fetchone():
                            continue
                        cursor.execute(
                            """
                            INSERT INTO users (username, email, password_hash, role, full_name, department_id, email_verified, onboarding_completed)
                            VALUES (%s, %s, %s, 'student', %s, %s, 1, 0)
                            """,
                            (r["usn"], r["email"], default_hash, r["full_name"], r["department_id"]),
                        )
                        uid = cursor.lastrowid
                        cursor.execute(
                            """
                            INSERT INTO students
                                (user_id, usn, full_name, email, mobile, department_id,
                                 semester, academic_year, college_name, admission_year)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, '2025-26', %s, %s)
                            """,
                            (
                                uid, r["usn"], r["full_name"], r["email"], r["phone"],
                                r["department_id"], r["semester"], Config.COLLEGE_NAME, r["admission_year"],
                            ),
                        )
                        inserted += 1
                finally:
                    cursor.close()

            from services.audit_service import record_audit_log
            record_audit_log(session["user_id"], "admin", "BULK_STUDENT_IMPORT", None, f"Imported {inserted} students via CSV")
            flash(f"Successfully imported {inserted} student(s) with default password Gecm@2026.", "success")
            return redirect(url_for("admin.students"))

        # Preview step
        file = request.files.get("csv_file")
        if not file or not file.filename.lower().endswith(".csv"):
            flash("Please upload a valid .csv file.", "danger")
            return redirect(url_for("admin.bulk_import_students"))

        dept_rows = query_all("SELECT id, code, name FROM departments")
        existing_usns = {r["usn"].upper() for r in query_all("SELECT usn FROM students")}
        existing_emails = {r["email"].lower() for r in query_all("SELECT email FROM users")}
        seen_usns = set()
        seen_emails = set()

        content = file.read().decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(content))

        preview_rows = []
        valid_rows = []
        invalid_count = 0

        for idx, row in enumerate(reader, start=1):
            usn = (row.get("usn") or "").strip().upper()
            full_name = (row.get("full_name") or "").strip()
            email = (row.get("email") or "").strip().lower()
            branch = (row.get("branch") or row.get("department_code") or "").strip()
            sem_raw = (row.get("semester") or "").strip()
            adm_raw = (row.get("admission_year") or "").strip()
            phone = (row.get("phone") or row.get("mobile") or "").strip()

            errs = []
            if not vtu_re.match(usn):
                errs.append("Invalid VTU USN format")
            if not full_name:
                errs.append("Missing full name")
            if not email_re.match(email):
                errs.append("Invalid email")
            if not phone_re.match(phone):
                errs.append("Phone must be 10 digits")
            dept = _match_department(branch, dept_rows)
            if not dept:
                errs.append(f"Unknown branch '{branch}'")
            try:
                sem = int(sem_raw)
                if sem < 1 or sem > 8:
                    errs.append("Semester must be 1-8")
            except ValueError:
                sem = 1
                errs.append("Invalid semester")
            try:
                adm_year = int(adm_raw)
            except ValueError:
                adm_year = 2023
                errs.append("Invalid admission year")

            if usn in existing_usns or usn in seen_usns:
                errs.append("Duplicate USN")
            if email in existing_emails or email in seen_emails:
                errs.append("Duplicate email")

            is_valid = len(errs) == 0
            if is_valid:
                seen_usns.add(usn)
                seen_emails.add(email)
                valid_rows.append({
                    "usn": usn,
                    "full_name": full_name,
                    "email": email,
                    "department_id": dept["id"],
                    "branch": dept["name"],
                    "semester": sem,
                    "admission_year": adm_year,
                    "phone": phone,
                })
            else:
                invalid_count += 1

            preview_rows.append({
                "row_num": idx,
                "valid": is_valid,
                "usn": usn,
                "full_name": full_name,
                "email": email,
                "branch": branch,
                "semester": sem_raw,
                "error": "; ".join(errs),
            })

        return render_template(
            "admin/bulk_import.html",
            preview_rows=preview_rows,
            valid_rows=valid_rows,
            valid_rows_json=json.dumps(valid_rows),
            invalid_count=invalid_count,
        )

    return render_template("admin/bulk_import.html", preview_rows=None, valid_rows=[], valid_rows_json="[]", invalid_count=0)


@admin_bp.route("/audit-logs")
@role_required("admin")
def audit_logs():
    from services.audit_service import list_audit_logs
    search = (request.args.get("search") or "").strip()
    role = (request.args.get("role") or "").strip()
    logs = list_audit_logs(search=search, role=role, limit=200)
    return render_template("admin/audit_logs.html", logs=logs, search=search, role=role)


@admin_bp.route("/audit-logs/export")
@role_required("admin")
def export_audit_logs():
    from services.audit_service import list_audit_logs
    search = (request.args.get("search") or "").strip()
    role = (request.args.get("role") or "").strip()
    logs = list_audit_logs(search=search, role=role, limit=1000)

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Timestamp", "Actor", "Role", "Action", "Application ID", "IP Address", "Details"])
    for l in logs:
        writer.writerow([
            l["created_at"],
            l.get("actor_name") or l.get("actor_username") or "Public",
            l["actor_role"],
            l["action_type"],
            l.get("application_uid") or "",
            l.get("ip_address") or "",
            l.get("details") or "",
        ])
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=gecm_audit_logs.csv"},
    )


@admin_bp.route("/students/import-csv", methods=["POST"])
@role_required("admin")
def import_students_csv():
    file = request.files.get("csv_file")
    if not file or not file.filename.lower().endswith(".csv"):
        flash("Please upload a valid .csv file.", "danger")
        return redirect(url_for("admin.students"))

    dept_rows = query_all("SELECT id, code FROM departments")
    dept_map = {d["code"].upper(): d["id"] for d in dept_rows}

    content = file.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(content))

    inserted = 0
    skipped = 0
    for row in reader:
        usn = (row.get("usn") or "").strip().upper()
        full_name = (row.get("full_name") or "").strip()
        email = (row.get("email") or "").strip().lower()
        mobile = (row.get("mobile") or "0000000000").strip()
        dept_code = (row.get("department_code") or "").strip().upper()
        semester = int(row.get("semester") or 1)
        academic_year = (row.get("academic_year") or "2025-26").strip()
        admission_year = int(row.get("admission_year") or 2023)

        if not usn or not full_name or not email or dept_code not in dept_map:
            skipped += 1
            continue
        if query_one("SELECT id FROM students WHERE usn = %s", (usn,)) or query_one(
            "SELECT id FROM users WHERE username = %s OR email = %s", (usn, email)
        ):
            skipped += 1
            continue

        dept_id = dept_map[dept_code]
        with get_db_connection(commit=True) as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    INSERT INTO users (username, email, password_hash, role, full_name, department_id)
                    VALUES (%s, %s, %s, 'student', %s, %s)
                    """,
                    (usn, email, generate_password_hash("Student@123"), full_name, dept_id),
                )
                uid = cursor.lastrowid
                cursor.execute(
                    """
                    INSERT INTO students
                        (user_id, usn, full_name, email, mobile, department_id,
                         semester, academic_year, college_name, admission_year)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (uid, usn, full_name, email, mobile, dept_id, semester, academic_year, Config.COLLEGE_NAME, admission_year),
                )
                inserted += 1
            finally:
                cursor.close()

    flash(f"CSV Import complete: {inserted} added, {skipped} skipped (duplicate USN/email or invalid row).", "info")
    return redirect(url_for("admin.students"))


@admin_bp.route("/documents")
@role_required("admin")
def documents():
    status_filter = (request.args.get("status") or "").strip()
    sql = """
        SELECT da.*, dt.name AS doc_name, dt.code AS doc_code,
               s.usn, s.full_name AS student_name, d.code AS dept_code,
               idocs.id AS issued_doc_id, idocs.certificate_number, idocs.verification_id, idocs.issued_at
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN students s ON s.id = da.student_id
        JOIN departments d ON d.id = da.department_id
        LEFT JOIN issued_documents idocs ON idocs.application_id = da.id
        WHERE 1=1
    """
    params = []
    if status_filter:
        sql += " AND da.status = %s"
        params.append(status_filter)
    else:
        sql += " AND da.status IN ('principal_approved','admin_verified','issued')"

    sql += " ORDER BY CASE WHEN da.status = 'principal_approved' THEN 0 WHEN da.status = 'admin_verified' THEN 1 ELSE 2 END, da.updated_at DESC"
    apps = query_all(sql, tuple(params))

    return render_template("admin/documents.html", apps=apps, status_filter=status_filter)


@admin_bp.route("/documents/<int:app_id>", methods=["GET", "POST"])
@role_required("admin")
def process_document(app_id):
    app, history, stages = get_application_detail(app_id)
    if not app:
        abort(404)

    if request.method == "POST":
        admin_user = query_one("SELECT id, username, role, full_name FROM users WHERE id = %s", (session["user_id"],))
        decision = (request.form.get("decision") or "verified").strip().lower()
        remarks = request.form.get("remarks") or ""
        returned_to_stage = request.form.get("returned_to_stage") or "hod_review"
        ok, msg = admin_verify_decide(app_id, admin_user, decision, remarks, returned_to_stage)
        flash(msg, "success" if ok else "danger")
        return redirect(url_for("admin.process_document", app_id=app_id))

    hod_reviews = query_all(
        "SELECT ha.*, u.full_name AS hod_name FROM hod_approvals ha JOIN users u ON u.id = ha.hod_user_id WHERE ha.application_id = %s ORDER BY ha.decided_at DESC",
        (app_id,),
    )
    principal_reviews = query_all(
        "SELECT pa.*, u.full_name AS principal_name FROM principal_approvals pa JOIN users u ON u.id = pa.principal_user_id WHERE pa.application_id = %s ORDER BY pa.decided_at DESC",
        (app_id,),
    )
    return render_template(
        "admin/process_document.html",
        app=app,
        history=history,
        stages=stages,
        hod_reviews=hod_reviews,
        principal_reviews=principal_reviews,
    )


@admin_bp.route("/documents/<int:app_id>/retry", methods=["POST"])
@role_required("admin")
def retry_certificate_generation(app_id):
    flash("Unauthorized: Only the Principal can perform final digital verification and issue the certificate.", "danger")
    return redirect(url_for("admin.process_document", app_id=app_id))


@admin_bp.route("/documents/<int:app_id>/revoke", methods=["POST"])
@role_required("admin")
def revoke_document(app_id):
    from services.document_service import revoke_certificate
    reason = request.form.get("reason") or ""
    ok, msg = revoke_certificate(app_id, session["user_id"], "admin", reason)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("admin.process_document", app_id=app_id))


@admin_bp.route("/documents/<int:app_id>/reissue", methods=["POST"])
@role_required("admin")
def reissue_document(app_id):
    from services.document_service import reissue_certificate
    reason = request.form.get("reason") or "Re-issued by Admin"
    ok, msg = reissue_certificate(app_id, session["user_id"], "admin", reason)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("admin.process_document", app_id=app_id))


@admin_bp.route("/documents/<int:app_id>/preview")
@role_required("admin")
def preview_certificate(app_id):
    if request.args.get("issued") == "1":
        doc = query_one("SELECT file_path FROM issued_documents WHERE application_id = %s", (app_id,))
        if doc:
            abs_path = safe_resolve_path(Config.GENERATED_DOCUMENTS_FOLDER, doc["file_path"])
            if abs_path and os.path.isfile(abs_path):
                return send_file(abs_path, mimetype="application/pdf")

    pdf_abs, err = create_preview_pdf(app_id)
    if err or not pdf_abs:
        abort(404, description=err or "Could not generate preview.")
    return send_file(pdf_abs, mimetype="application/pdf")


@admin_bp.route("/backups", methods=["GET", "POST"])
@role_required("admin")
def backups():
    if request.method == "POST":
        ok, msg = create_database_backup()
        if ok:
            flash(f"Database backup created: {msg}", "success")
        else:
            flash(f"Backup failed: {msg}", "danger")
        return redirect(url_for("admin.backups"))

    backup_list = list_backups()
    return render_template(
        "admin/backups.html",
        backups=backup_list,
        retention_days=Config.BACKUP_RETENTION_DAYS,
        max_files=Config.BACKUP_MAX_FILES,
    )


@admin_bp.route("/backups/download/<path:filename>")
@role_required("admin")
def download_backup(filename):
    safe_name = os.path.basename(filename)
    if not (safe_name.endswith(".sql") or safe_name.endswith(".sql.enc")):
        abort(404)
    abs_path = safe_resolve_path(Config.BACKUP_FOLDER, safe_name)
    if not abs_path or not os.path.isfile(abs_path):
        abort(404)
    ok_integrity, detail = verify_backup_integrity(safe_name)
    if not ok_integrity:
        flash(f"Backup integrity check failed: {detail}", "danger")
        return redirect(url_for("admin.backups"))
    return send_file(abs_path, as_attachment=True, download_name=safe_name)


@admin_bp.route("/backups/verify/<path:filename>", methods=["POST"])
@role_required("admin")
def verify_backup(filename):
    safe_name = os.path.basename(filename)
    ok, detail = verify_backup_integrity(safe_name)
    if ok:
        flash(f"Backup '{safe_name}' integrity & decryption verified (SHA-256: {detail[:16]}...).", "success")
    else:
        flash(f"Backup '{safe_name}' verification failed: {detail}", "danger")
    return redirect(url_for("admin.backups"))
