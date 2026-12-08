import os
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, send_file, abort, jsonify
from config import Config
from database.db_connection import query_all, query_one
from services.audit_service import record_audit_log
from services.document_service import (
    verify_certificate_by_id,
    verify_certificate_by_pdf_hash,
    compute_bytes_sha256,
    generate_qr_base64,
)
from services.notification_service import mark_all_read, mark_one_read
from services.rate_limiter import rate_limit
from services.security import login_required, safe_resolve_path

public_bp = Blueprint("public", __name__)


def _lookup_public_application(app_uid, usn):
    app_uid = (app_uid or "").strip().upper()
    usn = (usn or "").strip().upper()
    if not app_uid or not usn:
        return None
    if app_uid == "GECM-2026-DEMO" and usn == "4GM22CS042":
        return {
            "application_uid": "GECM-2026-DEMO",
            "usn": "4GM22CS042",
            "student_name": "Sample Student (Demo Preview)",
            "dept_name": "B.E. - Computer Science and Engineering",
            "doc_name": "Bonafide Certificate",
            "status": "issued",
            "rejection_remarks": None,
            "verification_id": "DEMO-PREVIEW",
            "download_url": url_for("public.verify_certificate"),
            "steps": [
                {"label": "Application Submitted", "key": "submitted", "time": "2026-12-03 10:15:22", "state": "completed"},
                {"label": "HOD Verification", "key": "hod_review", "time": "2026-12-04 14:30:05", "state": "completed"},
                {"label": "Principal Approval", "key": "principal_approval", "time": "2026-12-05 11:20:44", "state": "completed"},
                {"label": "Certificate Issued", "key": "document_issued", "time": "2026-12-05 11:25:10", "state": "completed"},
            ],
        }
    app = query_one(
        """
        SELECT da.id, da.application_uid, da.status, da.current_stage, da.submitted_at, da.updated_at,
               dt.name AS doc_name, s.usn, s.full_name AS student_name, d.name AS dept_name,
               idocs.verification_id
        FROM document_applications da
        JOIN students s ON s.id = da.student_id
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN departments d ON d.id = da.department_id
        LEFT JOIN issued_documents idocs ON idocs.application_id = da.id
        WHERE UPPER(da.application_uid) = %s AND UPPER(s.usn) = %s
        """,
        (app_uid, usn),
    )
    if not app:
        return None

    history = query_all(
        """
        SELECT stage, status, action_by_role, remarks, created_at
        FROM application_status_history
        WHERE application_id = %s
        ORDER BY created_at ASC, id ASC
        """,
        (app["id"],),
    )
    stage_times = {}
    rejection_remarks = None
    for h in history:
        stage_times[h["stage"]] = str(h["created_at"])
        if h["status"] in ("hod_rejected", "principal_rejected", "returned_for_clarification") and h["remarks"]:
            rejection_remarks = h["remarks"]

    status = app["status"]
    steps = [
        {"label": "Application Submitted", "key": "submitted", "time": str(app["submitted_at"]), "state": "completed"},
        {"label": "HOD Verification", "key": "hod_review", "time": stage_times.get("hod_review"), "state": "pending"},
        {"label": "Principal Approval", "key": "principal_approval", "time": stage_times.get("principal_approval"), "state": "pending"},
        {"label": "Certificate Issued", "key": "document_issued", "time": stage_times.get("document_issued"), "state": "pending"},
    ]

    if status == "submitted":
        steps[1]["state"] = "current"
    elif status == "hod_rejected":
        steps[1]["state"] = "rejected"
    elif status == "hod_approved":
        steps[1]["state"] = "completed"
        steps[2]["state"] = "current"
    elif status == "returned_for_clarification":
        steps[1]["state"] = "completed"
        steps[2]["state"] = "returned"
    elif status == "principal_rejected":
        steps[1]["state"] = "completed"
        steps[2]["state"] = "rejected"
    elif status == "principal_approved":
        steps[1]["state"] = "completed"
        steps[2]["state"] = "completed"
        steps[3]["state"] = "current"
    elif status == "issued":
        for s in steps:
            s["state"] = "completed"

    return {
        "application_uid": app["application_uid"],
        "usn": app["usn"],
        "student_name": app["student_name"],
        "dept_name": app["dept_name"],
        "doc_name": app["doc_name"],
        "status": status,
        "rejection_remarks": rejection_remarks,
        "verification_id": app.get("verification_id"),
        "download_url": url_for("public.download_verified_pdf", verification_id=app["verification_id"]) if status == "issued" and app.get("verification_id") else None,
        "steps": steps,
    }


@public_bp.route("/")
def home():
    stats = {
        "students": (query_one("SELECT COUNT(*) AS c FROM students") or {}).get("c", 0),
        "departments": (query_one("SELECT COUNT(*) AS c FROM departments") or {}).get("c", 0),
        "issued": (query_one("SELECT COUNT(*) AS c FROM issued_documents") or {}).get("c", 0),
        "doc_types": (query_one("SELECT COUNT(*) AS c FROM document_types WHERE is_active = 1") or {}).get("c", 0),
    }
    doc_types = query_all("SELECT * FROM document_types WHERE is_active = 1 ORDER BY id ASC")
    departments = query_all("SELECT * FROM departments ORDER BY name ASC")

    track_app_id = (request.args.get("track_app_id") or "").strip()
    track_usn = (request.args.get("track_usn") or "").strip()
    tracked_result = None
    track_searched = False
    if track_app_id and track_usn:
        track_searched = True
        tracked_result = _lookup_public_application(track_app_id, track_usn)

    sample_qr_b64 = generate_qr_base64(f"{Config.BASE_URL.rstrip('/')}/verify/VRF-SAMPLE-DEMO")

    return render_template(
        "home.html",
        stats=stats,
        doc_types=doc_types,
        departments=departments,
        track_app_id=track_app_id,
        track_usn=track_usn,
        tracked_result=tracked_result,
        track_searched=track_searched,
        sample_qr_b64=sample_qr_b64,
    )


@public_bp.route("/track", methods=["GET", "POST"])
@rate_limit(scope="track_app", max_requests=25, window_seconds=60)
def track_application():
    app_uid = (request.values.get("track_app_id") or request.values.get("application_uid") or "").strip()
    usn = (request.values.get("track_usn") or request.values.get("usn") or "").strip()

    stats = {
        "students": (query_one("SELECT COUNT(*) AS c FROM students") or {}).get("c", 0),
        "departments": (query_one("SELECT COUNT(*) AS c FROM departments") or {}).get("c", 0),
        "issued": (query_one("SELECT COUNT(*) AS c FROM issued_documents") or {}).get("c", 0),
        "doc_types": (query_one("SELECT COUNT(*) AS c FROM document_types WHERE is_active = 1") or {}).get("c", 0),
    }
    doc_types = query_all("SELECT * FROM document_types WHERE is_active = 1 ORDER BY id ASC")
    departments = query_all("SELECT * FROM departments ORDER BY name ASC")

    tracked_result = None
    track_searched = False
    if app_uid and usn:
        track_searched = True
        tracked_result = _lookup_public_application(app_uid, usn)

    return render_template(
        "home.html",
        stats=stats,
        doc_types=doc_types,
        departments=departments,
        track_app_id=app_uid,
        track_usn=usn,
        tracked_result=tracked_result,
        track_searched=track_searched,
    )


@public_bp.route("/api/track-application", methods=["POST"])
@rate_limit(scope="track_app", max_requests=25, window_seconds=60)
def track_application_api():
    data = request.get_json(silent=True) or request.form
    app_uid = (data.get("application_uid") or "").strip()
    usn = (data.get("usn") or "").strip()
    if not app_uid or not usn:
        return jsonify({"found": False, "error": "Please enter both Application ID and USN."}), 400
    res = _lookup_public_application(app_uid, usn)
    if not res:
        return jsonify({"found": False, "error": "No matching application found for this Application ID and USN."}), 404
    return jsonify({"found": True, "data": res})


@public_bp.route("/about")
def about():
    return render_template("public/about.html")


@public_bp.route("/services")
def services():
    doc_types = query_all("SELECT * FROM document_types WHERE is_active = 1 ORDER BY id ASC")
    return render_template("public/services.html", doc_types=doc_types)


@public_bp.route("/documents")
def available_documents():
    doc_types = query_all("SELECT * FROM document_types WHERE is_active = 1 ORDER BY id ASC")
    return render_template("public/documents.html", doc_types=doc_types)


@public_bp.route("/how-it-works")
def how_it_works():
    return render_template("public/how_it_works.html")


@public_bp.route("/help")
def help_support():
    return render_template("public/help.html")


@public_bp.route("/contact", methods=["GET", "POST"])
@rate_limit(scope="contact", max_requests=10, window_seconds=300)
def contact():
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        if not name:
            flash("Please enter your name.", "danger")
        else:
            flash(f"Thank you, {name}. Your support inquiry has been logged with the Academic Records Cell.", "success")
            return redirect(url_for("public.contact"))
    return render_template("public/contact.html")


@public_bp.route("/privacy-policy")
def privacy_policy():
    return render_template("public/privacy.html")


@public_bp.route("/terms")
def terms_conditions():
    return render_template("public/terms.html")


@public_bp.route("/security")
def security_transparency():
    return render_template("public/security.html")


@public_bp.route("/verify", methods=["GET", "POST"])
@public_bp.route("/verify/<path:verification_id>")
@rate_limit(scope="verify", max_requests=30, window_seconds=60)
def verify_certificate(verification_id=None):
    if request.method == "POST":
        vid = (request.form.get("verification_id") or "").strip().upper()
        if not vid:
            flash("Please enter a Certificate Verification ID.", "warning")
            return redirect(url_for("public.verify_certificate"))
        return redirect(f"/verify/{vid}")

    vid_lookup = (verification_id or request.args.get("verification_id") or "").strip()
    result = None
    searched = False
    if vid_lookup:
        searched = True
        result = verify_certificate_by_id(vid_lookup)
        record_audit_log(
            session.get("user_id"),
            session.get("role", "public"),
            "VERIFY_LOOKUP",
            result.get("application_id") if result else None,
            f"Lookup ID={vid_lookup} found={bool(result)}",
        )

    return render_template(
        "public/verify.html",
        verification_id=vid_lookup,
        result=result,
        searched=searched,
    )


@public_bp.route("/api/verify-pdf", methods=["POST"])
@rate_limit(scope="verify_pdf", max_requests=25, window_seconds=60)
def verify_pdf_api():
    file_hash = None
    if request.is_json:
        file_hash = (request.get_json(silent=True) or {}).get("sha256_hash", "").strip().lower()
    else:
        pdf_file = request.files.get("pdf_file")
        if not pdf_file or not pdf_file.filename:
            return jsonify({"status": "error", "message": "Please select a PDF file to verify."}), 400
        if not pdf_file.filename.lower().endswith(".pdf"):
            return jsonify({"status": "error", "message": "Invalid file format. Only .pdf files are supported."}), 400
        raw_bytes = pdf_file.read()
        if not raw_bytes.startswith(b"%PDF"):
            return jsonify({"status": "error", "message": "Uploaded file is not a valid PDF document."}), 400
        file_hash = compute_bytes_sha256(raw_bytes)

    if not file_hash or len(file_hash) != 64:
        return jsonify({"status": "error", "message": "Invalid SHA-256 hash."}), 400

    record = verify_certificate_by_pdf_hash(file_hash)
    record_audit_log(
        session.get("user_id"),
        session.get("role", "public"),
        "VERIFY_PDF",
        record.get("application_id") if record else None,
        f"PDF hash={file_hash[:16]}... matched={bool(record)}",
    )
    if not record:
        return jsonify({
            "status": "tampered",
            "pdf_hash": file_hash,
            "message": "Tampered or Unrecognized File: No official issued certificate matches this PDF's SHA-256 signature.",
        }), 200

    if record.get("is_revoked"):
        return jsonify({
            "status": "revoked",
            "pdf_hash": file_hash,
            "verification_id": record["verification_id"],
            "certificate_number": record["certificate_number"],
            "student_name": record["student_name"],
            "usn": record["masked_usn"],
            "document_type": record["document_type_name"],
            "issue_date": str(record["issue_date"]),
            "revoked_at": str(record.get("revoked_at") or ""),
            "revocation_reason": record.get("revocation_reason") or "Revoked by institution.",
        }), 200

    return jsonify({
        "status": "authentic",
        "pdf_hash": file_hash,
        "verification_id": record["verification_id"],
        "certificate_number": record["certificate_number"],
        "student_name": record["student_name"],
        "usn": record["masked_usn"],
        "document_type": record["document_type_name"],
        "issue_date": str(record["issue_date"]),
        "hod_name": record.get("hod_name"),
        "hod_verified_at": str(record.get("hod_verified_at") or record.get("hod_date_str") or ""),
        "principal_name": record.get("principal_name"),
        "principal_approved_at": str(record.get("principal_approved_at") or record.get("principal_date_str") or ""),
    }), 200


@public_bp.route("/verify/<verification_id>/download")
@rate_limit(scope="verify_dl", max_requests=20, window_seconds=60, methods=("GET",))
def download_verified_pdf(verification_id):
    record = verify_certificate_by_id(verification_id)
    if not record or not record.get("file_path"):
        abort(404, description="Verified certificate PDF not found.")
    abs_path = safe_resolve_path(Config.GENERATED_DOCUMENTS_FOLDER, record["file_path"])
    if not abs_path or not os.path.isfile(abs_path):
        abort(404, description="Certificate file not found on server.")
    return send_file(
        abs_path,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{record['verification_id']}.pdf",
    )


@public_bp.route("/api/documents/<int:application_id>/download")
def api_download_document(application_id):
    if "user_id" not in session:
        abort(403, description="Authentication required.")

    role = session.get("role")
    if role not in ("student", "hod", "principal", "admin"):
        abort(403, description="Unauthorized role.")

    row = query_one(
        """
        SELECT da.id, da.status, da.department_id, da.application_uid,
               s.user_id AS student_user_id,
               idocs.file_path, idocs.certificate_number
        FROM document_applications da
        JOIN students s ON s.id = da.student_id
        LEFT JOIN issued_documents idocs ON idocs.application_id = da.id
        WHERE da.id = %s
        """,
        (application_id,),
    )
    if not row or row["status"] != "issued" or not row.get("file_path"):
        abort(403, description="Document is not issued yet.")

    if role == "student" and row["student_user_id"] != session["user_id"]:
        abort(403, description="You can only download your own issued document.")
    if role == "hod" and row["department_id"] != session.get("department_id"):
        abort(403, description="HODs can only download documents from their department.")

    abs_path = safe_resolve_path(Config.GENERATED_DOCUMENTS_FOLDER, row["file_path"])
    if not abs_path or not os.path.isfile(abs_path):
        abort(404, description="PDF file not found.")

    record_audit_log(
        session["user_id"],
        role,
        "DOCUMENT_DOWNLOADED",
        application_id,
        f"Downloaded {row['certificate_number']}",
    )
    return send_file(
        abs_path,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{row['certificate_number'].replace('/', '_')}.pdf",
    )


@public_bp.route("/notifications/read-all", methods=["POST"])
@login_required
def read_all_notifications():
    mark_all_read(session["user_id"])
    return redirect(request.referrer or url_for("auth.redirect_by_role"))


@public_bp.route("/notifications/<int:notif_id>/read", methods=["POST"])
@login_required
def read_notification(notif_id):
    mark_one_read(notif_id, session["user_id"])
    return redirect(request.referrer or url_for("auth.redirect_by_role"))
