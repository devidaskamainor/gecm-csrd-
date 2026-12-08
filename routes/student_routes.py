import os
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, send_file, abort
from config import Config
from database.db_connection import query_one, query_all, execute_write
from services.application_service import (
    submit_application,
    resubmit_returned_application,
    get_application_detail,
)
from services.security import role_required, save_uploaded_file, safe_resolve_path

student_bp = Blueprint("student", __name__, url_prefix="/student")


def _get_current_student():
    return query_one(
        """
        SELECT s.*, d.code AS dept_code, d.name AS dept_name
        FROM students s
        JOIN departments d ON d.id = s.department_id
        WHERE s.user_id = %s
        """,
        (session["user_id"],),
    )


@student_bp.route("/dashboard")
@role_required("student")
def dashboard():
    student = _get_current_student()
    if not student:
        flash("Student profile not found.", "danger")
        return redirect(url_for("auth.logout"))

    counts = query_one(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status IN ('submitted','hod_approved','principal_approved','returned_for_clarification') THEN 1 ELSE 0 END) AS pending,
            SUM(CASE WHEN status IN ('hod_approved','principal_approved','issued') THEN 1 ELSE 0 END) AS approved,
            SUM(CASE WHEN status IN ('hod_rejected','principal_rejected') THEN 1 ELSE 0 END) AS rejected,
            SUM(CASE WHEN status = 'issued' THEN 1 ELSE 0 END) AS issued
        FROM document_applications
        WHERE student_id = %s
        """,
        (student["id"],),
    )

    recent_apps = query_all(
        """
        SELECT da.*, dt.name AS doc_name, dt.code AS doc_code
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        WHERE da.student_id = %s
        ORDER BY da.updated_at DESC
        LIMIT 5
        """,
        (student["id"],),
    )

    recent_activity = query_all(
        """
        SELECT ash.*, da.application_uid, dt.name AS doc_name
        FROM application_status_history ash
        JOIN document_applications da ON da.id = ash.application_id
        JOIN document_types dt ON dt.id = da.document_type_id
        WHERE da.student_id = %s
        ORDER BY ash.created_at DESC
        LIMIT 8
        """,
        (student["id"],),
    )

    latest_app_stages = None
    if recent_apps:
        _, _, latest_app_stages = get_application_detail(recent_apps[0]["id"])

    return render_template(
        "student/dashboard.html",
        student=student,
        counts=counts,
        recent_apps=recent_apps,
        recent_activity=recent_activity,
        latest_app_stages=latest_app_stages,
        latest_app=recent_apps[0] if recent_apps else None,
    )


@student_bp.route("/profile", methods=["GET", "POST"])
@role_required("student")
def profile():
    student = _get_current_student()
    academic_records = query_all(
        "SELECT * FROM academic_records WHERE student_id = %s ORDER BY semester ASC",
        (student["id"],),
    )

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        dob = request.form.get("dob") or None
        gender = request.form.get("gender") or student["gender"]
        email = (request.form.get("email") or "").strip().lower()
        mobile = (request.form.get("mobile") or "").strip()
        address = (request.form.get("address") or "").strip()

        if not full_name or not email or not mobile:
            flash("Name, email, and mobile number are required.", "danger")
            return redirect(url_for("student.profile"))

        photo_path = student.get("photo_path")
        if "photo" in request.files and request.files["photo"].filename:
            saved_rel, err = save_uploaded_file(
                request.files["photo"], "photos", Config.ALLOWED_PHOTO_EXTENSIONS
            )
            if err:
                flash(err, "danger")
                return redirect(url_for("student.profile"))
            photo_path = saved_rel

        execute_write(
            """
            UPDATE students
            SET full_name = %s, dob = %s, gender = %s, email = %s, mobile = %s,
                address = %s, photo_path = %s
            WHERE id = %s
            """,
            (full_name, dob, gender, email, mobile, address, photo_path, student["id"]),
        )
        execute_write("UPDATE users SET full_name = %s, email = %s WHERE id = %s", (full_name, email, session["user_id"]))
        session["full_name"] = full_name
        flash("Profile updated successfully.", "success")
        return redirect(url_for("student.profile"))

    return render_template("student/profile.html", student=student, academic_records=academic_records)


@student_bp.route("/apply", methods=["GET", "POST"])
@role_required("student")
def apply_document():
    student = _get_current_student()
    doc_types = query_all("SELECT * FROM document_types WHERE is_active = 1 ORDER BY id ASC")
    selected_code = request.args.get("type", "BONAFIDE").upper()

    if request.method == "POST":
        document_type_id = request.form.get("document_type_id", type=int)
        purpose = (request.form.get("purpose") or "").strip()

        doc_type = query_one("SELECT * FROM document_types WHERE id = %s AND is_active = 1", (document_type_id,))
        if not doc_type:
            flash("Invalid document type selected.", "danger")
            return redirect(url_for("student.apply_document"))

        if not purpose or len(purpose) < 5:
            flash("Please provide a clear purpose (at least 5 characters).", "danger")
            return redirect(url_for("student.apply_document", type=doc_type["code"]))

        additional_details = {}
        for key in ("required_by_date", "copies", "institution_name", "reason_for_leaving", "semester_requested", "remarks"):
            val = (request.form.get(key) or "").strip()
            if val:
                additional_details[key] = val

        supporting_rel = None
        if "supporting_doc" in request.files and request.files["supporting_doc"].filename:
            supporting_rel, err = save_uploaded_file(
                request.files["supporting_doc"], "supporting", Config.ALLOWED_SUPPORTING_EXTENSIONS
            )
            if err:
                flash(err, "danger")
                return redirect(url_for("student.apply_document", type=doc_type["code"]))
        elif doc_type["requires_supporting_doc"]:
            flash(f"{doc_type['name']} requires a supporting document (e.g., No-Dues / Fee Receipt).", "danger")
            return redirect(url_for("student.apply_document", type=doc_type["code"]))

        _, app_uid = submit_application(
            student, document_type_id, purpose, additional_details, supporting_rel
        )
        flash(f"Application {app_uid} submitted successfully and forwarded to your HOD.", "success")
        return redirect(url_for("student.applications"))

    return render_template(
        "student/apply.html",
        student=student,
        doc_types=doc_types,
        selected_code=selected_code,
    )


@student_bp.route("/applications")
@role_required("student")
def applications():
    student = _get_current_student()
    status_filter = (request.args.get("status") or "").strip()
    sql = """
        SELECT da.*, dt.name AS doc_name, dt.code AS doc_code
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        WHERE da.student_id = %s
    """
    params = [student["id"]]
    if status_filter:
        sql += " AND da.status = %s"
        params.append(status_filter)
    sql += " ORDER BY da.submitted_at DESC"
    apps = query_all(sql, tuple(params))
    return render_template("student/applications.html", student=student, apps=apps, status_filter=status_filter)


@student_bp.route("/applications/<int:app_id>", methods=["GET", "POST"])
@role_required("student")
def application_detail(app_id):
    student = _get_current_student()
    app, history, stages = get_application_detail(app_id)
    if not app or app["student_id"] != student["id"]:
        abort(403, description="You can only access your own applications.")

    if request.method == "POST":
        purpose = (request.form.get("purpose") or "").strip()
        if not purpose:
            flash("Purpose is required to resubmit.", "danger")
            return redirect(url_for("student.application_detail", app_id=app_id))

        supporting_rel = None
        if "supporting_doc" in request.files and request.files["supporting_doc"].filename:
            supporting_rel, err = save_uploaded_file(
                request.files["supporting_doc"], "supporting", Config.ALLOWED_SUPPORTING_EXTENSIONS
            )
            if err:
                flash(err, "danger")
                return redirect(url_for("student.application_detail", app_id=app_id))

        ok, msg = resubmit_returned_application(app_id, student, purpose, app.get("additional_details_dict"), supporting_rel)
        flash(msg, "success" if ok else "danger")
        return redirect(url_for("student.application_detail", app_id=app_id))

    return render_template(
        "student/application_detail.html",
        student=student,
        app=app,
        history=history,
        stages=stages,
    )


@student_bp.route("/documents")
@role_required("student")
def my_documents():
    student = _get_current_student()
    docs = query_all(
        """
        SELECT idocs.*, dt.name AS doc_name, dt.code AS doc_code, da.application_uid, da.purpose
        FROM issued_documents idocs
        JOIN document_types dt ON dt.id = idocs.document_type_id
        JOIN document_applications da ON da.id = idocs.application_id
        WHERE idocs.student_id = %s
        ORDER BY idocs.issued_at DESC
        """,
        (student["id"],),
    )
    return render_template("student/documents.html", student=student, docs=docs)


@student_bp.route("/documents/<int:doc_id>/<action>")
@role_required("student")
def access_document(doc_id, action):
    if action not in ("preview", "download"):
        abort(404)
    student = _get_current_student()
    doc = query_one("SELECT * FROM issued_documents WHERE id = %s", (doc_id,))
    if not doc or doc["student_id"] != student["id"]:
        abort(403, description="Unauthorized access to document.")
    abs_path = safe_resolve_path(Config.GENERATED_DOCUMENTS_FOLDER, doc["file_path"])
    if not abs_path or not os.path.isfile(abs_path):
        abort(404, description="Document file not found.")
    return send_file(
        abs_path,
        mimetype="application/pdf",
        as_attachment=(action == "download"),
        download_name=f"{doc['certificate_number'].replace('/', '_')}.pdf",
    )
