import os
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, abort, send_file
from config import Config
from database.db_connection import query_one, query_all
from services.application_service import get_application_detail
from services.approval_service import hod_decide
from services.document_service import create_preview_pdf
from services.security import role_required, safe_resolve_path

hod_bp = Blueprint("hod", __name__, url_prefix="/hod")


def _get_hod_context():
    return query_one(
        """
        SELECT u.*, d.code AS dept_code, d.name AS dept_name
        FROM users u
        JOIN departments d ON d.id = u.department_id
        WHERE u.id = %s AND u.role = 'hod'
        """,
        (session["user_id"],),
    )


@hod_bp.route("/dashboard")
@role_required("hod")
def dashboard():
    hod = _get_hod_context()
    if not hod:
        flash("HOD department assignment missing.", "danger")
        return redirect(url_for("auth.logout"))

    dept_id = hod["department_id"]
    total_students = (query_one("SELECT COUNT(*) AS c FROM students WHERE department_id = %s", (dept_id,)) or {}).get("c", 0)
    counts = query_one(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status = 'submitted' THEN 1 ELSE 0 END) AS new_apps,
            SUM(CASE WHEN status = 'submitted' OR (status = 'returned_for_clarification' AND (returned_to_stage IS NULL OR returned_to_stage = 'hod_review')) THEN 1 ELSE 0 END) AS pending_reviews,
            SUM(CASE WHEN status IN ('hod_approved','principal_approved','issued') THEN 1 ELSE 0 END) AS recommended,
            SUM(CASE WHEN status = 'hod_rejected' THEN 1 ELSE 0 END) AS rejected
        FROM document_applications
        WHERE department_id = %s
        """,
        (dept_id,),
    )

    search = (request.args.get("search") or "").strip()
    doc_type_id = request.args.get("doc_type_id", type=int)
    status = (request.args.get("status") or "").strip()
    sort = (request.args.get("sort") or "newest").strip()

    sql = """
        SELECT da.*, dt.name AS doc_name, dt.code AS doc_code, s.usn, s.full_name AS student_name, s.semester
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN students s ON s.id = da.student_id
        WHERE da.department_id = %s
    """
    params = [dept_id]
    if search:
        sql += " AND (s.usn LIKE %s OR s.full_name LIKE %s OR da.application_uid LIKE %s)"
        like = f"%{search}%"
        params.extend([like, like, like])
    if doc_type_id:
        sql += " AND da.document_type_id = %s"
        params.append(doc_type_id)
    if status:
        sql += " AND da.status = %s"
        params.append(status)

    order_clause = "ORDER BY da.submitted_at ASC" if sort == "oldest" else "ORDER BY da.submitted_at DESC"
    sql += f" {order_clause} LIMIT 15"
    recent_apps = query_all(sql, tuple(params))
    doc_types = query_all("SELECT * FROM document_types ORDER BY name ASC")

    return render_template(
        "hod/dashboard.html",
        hod=hod,
        total_students=total_students,
        counts=counts,
        recent_apps=recent_apps,
        doc_types=doc_types,
        search=search,
        doc_type_id=doc_type_id,
        status=status,
        sort=sort,
    )


@hod_bp.route("/applications")
@role_required("hod")
def applications():
    hod = _get_hod_context()
    dept_id = hod["department_id"]

    search = (request.args.get("search") or "").strip()
    doc_type_id = request.args.get("doc_type_id", type=int)
    status = (request.args.get("status") or "").strip()
    sort = (request.args.get("sort") or "newest").strip()

    sql = """
        SELECT da.*, dt.name AS doc_name, dt.code AS doc_code, s.usn, s.full_name AS student_name, s.semester
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN students s ON s.id = da.student_id
        WHERE da.department_id = %s
    """
    params = [dept_id]
    if search:
        sql += " AND (s.usn LIKE %s OR s.full_name LIKE %s OR da.application_uid LIKE %s)"
        like = f"%{search}%"
        params.extend([like, like, like])
    if doc_type_id:
        sql += " AND da.document_type_id = %s"
        params.append(doc_type_id)
    if status:
        sql += " AND da.status = %s"
        params.append(status)

    sql += " ORDER BY da.submitted_at DESC"
    apps = query_all(sql, tuple(params))
    doc_types = query_all("SELECT * FROM document_types ORDER BY name ASC")
    return render_template(
        "hod/applications.html",
        hod=hod,
        apps=apps,
        doc_types=doc_types,
        search=search,
        doc_type_id=doc_type_id,
        status=status,
    )


@hod_bp.route("/applications/<int:app_id>", methods=["GET", "POST"])
@role_required("hod")
def application_detail(app_id):
    hod = _get_hod_context()
    app, history, stages = get_application_detail(app_id)
    if not app or app["department_id"] != hod["department_id"]:
        abort(403, description="Unauthorized: Application belongs to another department.")

    if request.method == "POST":
        decision = request.form.get("decision")
        remarks = request.form.get("remarks") or ""
        ok, msg = hod_decide(app_id, hod, decision, remarks)
        flash(msg, "success" if ok else "danger")
        return redirect(url_for("hod.application_detail", app_id=app_id))

    academic_records = query_all(
        "SELECT * FROM academic_records WHERE student_id = %s ORDER BY semester ASC",
        (app["student_id"],),
    )
    hod_history = query_all(
        """
        SELECT ha.*, u.full_name AS hod_name
        FROM hod_approvals ha
        JOIN users u ON u.id = ha.hod_user_id
        WHERE ha.application_id = %s
        ORDER BY ha.decided_at DESC
        """,
        (app_id,),
    )
    return render_template(
        "hod/application_detail.html",
        hod=hod,
        app=app,
        history=history,
        stages=stages,
        academic_records=academic_records,
        hod_history=hod_history,
    )


@hod_bp.route("/applications/<int:app_id>/supporting")
@role_required("hod")
def view_supporting(app_id):
    hod = _get_hod_context()
    app = query_one("SELECT department_id, supporting_doc_path FROM document_applications WHERE id = %s", (app_id,))
    if not app or app["department_id"] != hod["department_id"] or not app["supporting_doc_path"]:
        abort(403)
    abs_path = safe_resolve_path(Config.UPLOAD_FOLDER, app["supporting_doc_path"])
    if not abs_path or not os.path.isfile(abs_path):
        abort(404)
    return send_file(abs_path)


@hod_bp.route("/applications/<int:app_id>/preview-draft")
@role_required("hod")
def preview_draft(app_id):
    hod = _get_hod_context()
    app = query_one("SELECT department_id FROM document_applications WHERE id = %s", (app_id,))
    if not app or app["department_id"] != hod["department_id"]:
        abort(403)
    pdf_abs, err = create_preview_pdf(app_id)
    if err or not pdf_abs:
        abort(404)
    return send_file(pdf_abs, mimetype="application/pdf")


@hod_bp.route("/applications/bulk-approve", methods=["POST"])
@role_required("hod")
def bulk_approve():
    hod = _get_hod_context()
    app_ids = request.form.getlist("app_ids")
    if not app_ids:
        flash("Select at least one Bonafide or Study certificate to bulk approve.", "warning")
        return redirect(url_for("hod.applications"))

    approved_count = 0
    for raw_id in app_ids:
        try:
            aid = int(raw_id)
        except ValueError:
            continue
        row = query_one(
            """
            SELECT da.id, da.department_id, dt.code AS doc_code
            FROM document_applications da
            JOIN document_types dt ON dt.id = da.document_type_id
            WHERE da.id = %s
            """,
            (aid,),
        )
        if row and row["department_id"] == hod["department_id"] and row["doc_code"] in ("BONAFIDE", "STUDY"):
            ok, _ = hod_decide(aid, hod, "approved", "Bulk verified and recommended by HOD.")
            if ok:
                approved_count += 1

    flash(f"Bulk approval complete: {approved_count} application(s) forwarded to Principal.", "success" if approved_count else "warning")
    return redirect(url_for("hod.applications"))
