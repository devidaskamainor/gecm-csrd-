import os
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, abort, send_file
from config import Config
from database.db_connection import query_one, query_all
from services.application_service import get_application_detail
from services.approval_service import principal_decide, principal_final_verify_decide
from services.document_service import create_preview_pdf
from services.security import role_required, safe_resolve_path

principal_bp = Blueprint("principal", __name__, url_prefix="/principal")


def _get_principal_user():
    return query_one("SELECT * FROM users WHERE id = %s AND role = 'principal'", (session["user_id"],))


@principal_bp.route("/dashboard")
@role_required("principal")
def dashboard():
    counts = query_one(
        """
        SELECT
            SUM(CASE WHEN status IN ('hod_approved','principal_approved','admin_verified','principal_rejected','returned_for_clarification','issued') THEN 1 ELSE 0 END) AS total_received,
            SUM(CASE WHEN status = 'hod_approved' THEN 1 ELSE 0 END) AS awaiting_approval,
            SUM(CASE WHEN status = 'admin_verified' THEN 1 ELSE 0 END) AS awaiting_final_verification,
            SUM(CASE WHEN status IN ('principal_approved','admin_verified','issued') THEN 1 ELSE 0 END) AS approved,
            SUM(CASE WHEN status = 'principal_rejected' THEN 1 ELSE 0 END) AS rejected,
            SUM(CASE WHEN status = 'returned_for_clarification' THEN 1 ELSE 0 END) AS returned
        FROM document_applications
        """
    )

    recent_processed = query_all(
        """
        SELECT pa.*, da.application_uid, dt.name AS doc_name, s.usn, s.full_name AS student_name, d.code AS dept_code
        FROM principal_approvals pa
        JOIN document_applications da ON da.id = pa.application_id
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN students s ON s.id = da.student_id
        JOIN departments d ON d.id = da.department_id
        ORDER BY pa.decided_at DESC
        LIMIT 8
        """
    )

    search = (request.args.get("search") or "").strip()
    dept_id = request.args.get("department_id", type=int)
    doc_type_id = request.args.get("doc_type_id", type=int)
    status = (request.args.get("status") or "").strip()
    sort = (request.args.get("sort") or "newest").strip()

    sql = """
        SELECT da.*, dt.name AS doc_name, dt.code AS doc_code, s.usn, s.full_name AS student_name, d.code AS dept_code
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN students s ON s.id = da.student_id
        JOIN departments d ON d.id = da.department_id
        WHERE da.status IN ('hod_approved','principal_approved','admin_verified','principal_rejected','returned_for_clarification','issued')
    """
    params = []
    if search:
        sql += " AND (s.usn LIKE %s OR da.application_uid LIKE %s OR s.full_name LIKE %s)"
        like = f"%{search}%"
        params.extend([like, like, like])
    if dept_id:
        sql += " AND da.department_id = %s"
        params.append(dept_id)
    if doc_type_id:
        sql += " AND da.document_type_id = %s"
        params.append(doc_type_id)
    if status:
        sql += " AND da.status = %s"
        params.append(status)

    order_clause = "ORDER BY da.submitted_at ASC" if sort == "oldest" else "ORDER BY CASE WHEN da.status = 'hod_approved' THEN 0 ELSE 1 END, da.updated_at DESC"
    sql += f" {order_clause} LIMIT 15"
    awaiting_list = query_all(sql, tuple(params))
    final_verification_list = query_all(
        """
        SELECT da.*, dt.name AS doc_name, dt.code AS doc_code, s.usn, s.full_name AS student_name, d.code AS dept_code
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN students s ON s.id = da.student_id
        JOIN departments d ON d.id = da.department_id
        WHERE da.status = 'admin_verified'
        ORDER BY da.updated_at ASC
        """
    )
    departments = query_all("SELECT * FROM departments ORDER BY name ASC")
    doc_types = query_all("SELECT * FROM document_types ORDER BY name ASC")

    return render_template(
        "principal/dashboard.html",
        counts=counts,
        recent_processed=recent_processed,
        awaiting_list=awaiting_list,
        final_verification_list=final_verification_list,
        departments=departments,
        doc_types=doc_types,
        search=search,
        dept_id=dept_id,
        doc_type_id=doc_type_id,
        status=status,
        sort=sort,
    )


@principal_bp.route("/applications")
@role_required("principal")
def applications():
    search = (request.args.get("search") or "").strip()
    dept_id = request.args.get("department_id", type=int)
    doc_type_id = request.args.get("doc_type_id", type=int)
    status = (request.args.get("status") or "").strip()
    sort = (request.args.get("sort") or "newest").strip()

    sql = """
        SELECT da.*, dt.name AS doc_name, dt.code AS doc_code, s.usn, s.full_name AS student_name,
               d.code AS dept_code, d.name AS dept_name
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN students s ON s.id = da.student_id
        JOIN departments d ON d.id = da.department_id
        WHERE da.status IN ('hod_approved','principal_approved','admin_verified','principal_rejected','returned_for_clarification','issued')
    """
    params = []
    if search:
        sql += " AND (s.usn LIKE %s OR da.application_uid LIKE %s OR s.full_name LIKE %s)"
        like = f"%{search}%"
        params.extend([like, like, like])
    if dept_id:
        sql += " AND da.department_id = %s"
        params.append(dept_id)
    if doc_type_id:
        sql += " AND da.document_type_id = %s"
        params.append(doc_type_id)
    if status:
        sql += " AND da.status = %s"
        params.append(status)

    sql += " ORDER BY CASE WHEN da.status = 'hod_approved' THEN 0 ELSE 1 END, da.updated_at DESC"
    apps = query_all(sql, tuple(params))
    departments = query_all("SELECT * FROM departments ORDER BY name ASC")
    doc_types = query_all("SELECT * FROM document_types ORDER BY name ASC")

    return render_template(
        "principal/applications.html",
        apps=apps,
        departments=departments,
        doc_types=doc_types,
        search=search,
        dept_id=dept_id,
        doc_type_id=doc_type_id,
        status=status,
    )


@principal_bp.route("/applications/<int:app_id>", methods=["GET", "POST"])
@role_required("principal")
def application_detail(app_id):
    principal_user = _get_principal_user()
    app, history, stages = get_application_detail(app_id)
    if not app:
        abort(404)

    if request.method == "POST":
        decision = request.form.get("decision")
        remarks = request.form.get("remarks") or ""
        if app["status"] == "admin_verified" or request.form.get("stage") == "final_verification":
            returned_to_stage = request.form.get("returned_to_stage") or "admin_processing"
            ok, msg = principal_final_verify_decide(app_id, principal_user, decision, remarks, returned_to_stage)
        else:
            returned_to_stage = request.form.get("returned_to_stage") or "hod_review"
            ok, msg = principal_decide(app_id, principal_user, decision, remarks, returned_to_stage)
        flash(msg, "success" if ok else "danger")
        return redirect(url_for("principal.application_detail", app_id=app_id))

    hod_reviews = query_all(
        """
        SELECT ha.*, u.full_name AS hod_name
        FROM hod_approvals ha
        JOIN users u ON u.id = ha.hod_user_id
        WHERE ha.application_id = %s
        ORDER BY ha.decided_at DESC
        """,
        (app_id,),
    )
    principal_history = query_all(
        """
        SELECT pa.*, u.full_name AS principal_name
        FROM principal_approvals pa
        JOIN users u ON u.id = pa.principal_user_id
        WHERE pa.application_id = %s
        ORDER BY pa.decided_at DESC
        """,
        (app_id,),
    )
    admin_verifications = query_all(
        """
        SELECT av.*, u.full_name AS admin_name
        FROM admin_verifications av
        JOIN users u ON u.id = av.admin_user_id
        WHERE av.application_id = %s
        ORDER BY av.decided_at DESC
        """,
        (app_id,),
    )
    return render_template(
        "principal/application_detail.html",
        app=app,
        history=history,
        stages=stages,
        hod_reviews=hod_reviews,
        principal_history=principal_history,
        admin_verifications=admin_verifications,
    )


@principal_bp.route("/applications/<int:app_id>/supporting")
@role_required("principal")
def view_supporting(app_id):
    app = query_one("SELECT supporting_doc_path FROM document_applications WHERE id = %s", (app_id,))
    if not app or not app["supporting_doc_path"]:
        abort(404)
    abs_path = safe_resolve_path(Config.UPLOAD_FOLDER, app["supporting_doc_path"])
    if not abs_path or not os.path.isfile(abs_path):
        abort(404)
    return send_file(abs_path)


@principal_bp.route("/applications/<int:app_id>/preview-draft")
@role_required("principal")
def preview_draft(app_id):
    pdf_abs, err = create_preview_pdf(app_id)
    if err or not pdf_abs:
        abort(404)
    return send_file(pdf_abs, mimetype="application/pdf")


@principal_bp.route("/applications/<int:app_id>/revoke", methods=["POST"])
@role_required("principal")
def revoke_document(app_id):
    from services.document_service import revoke_certificate
    reason = request.form.get("reason") or ""
    ok, msg = revoke_certificate(app_id, session["user_id"], "principal", reason)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("principal.application_detail", app_id=app_id))


@principal_bp.route("/applications/<int:app_id>/reissue", methods=["POST"])
@role_required("principal")
def reissue_document(app_id):
    from services.document_service import reissue_certificate
    reason = request.form.get("reason") or "Re-issued by Principal"
    ok, msg = reissue_certificate(app_id, session["user_id"], "principal", reason)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("principal.application_detail", app_id=app_id))


@principal_bp.route("/applications/bulk-approve", methods=["POST"])
@role_required("principal")
def bulk_approve():
    principal_user = _get_principal_user()
    app_ids = request.form.getlist("app_ids")
    if not app_ids:
        flash("Select at least one Bonafide or Study certificate to bulk approve.", "warning")
        return redirect(url_for("principal.applications"))

    approved_count = 0
    for raw_id in app_ids:
        try:
            aid = int(raw_id)
        except ValueError:
            continue
        row = query_one(
            """
            SELECT da.id, dt.code AS doc_code
            FROM document_applications da
            JOIN document_types dt ON dt.id = da.document_type_id
            WHERE da.id = %s
            """,
            (aid,),
        )
        if row and row["doc_code"] in ("BONAFIDE", "STUDY"):
            ok, _ = principal_decide(aid, principal_user, "approved", "Bulk final approval by Principal.")
            if ok:
                approved_count += 1

    flash(f"Bulk final approval complete: {approved_count} application(s) forwarded to Admin.", "success" if approved_count else "warning")
    return redirect(url_for("principal.applications"))
