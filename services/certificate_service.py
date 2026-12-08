import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from datetime import datetime, date
from config import Config
from database.db_connection import get_db_connection
from services.document_service import generate_qr_code, generate_certificate_pdf, compute_file_sha256
from services.logger import log_app_error, get_logger
from services.security import mask_usn

DOC_CODE_TO_LATEX = {
    "BONAFIDE": ("bonafide", "BON"),
    "STUDY": ("study", "STD"),
    "TRANSFER": ("transfer", "TC"),
    "MARKS_CARD": ("marks", "MC"),
}

_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_LATEX_RE = re.compile(r"([\\&%$#_{}~^])")


def escape_latex(value):
    if value is None:
        return ""
    text = str(value)
    return _LATEX_RE.sub(lambda m: _LATEX_ESCAPES[m.group(1)], text)


def compute_canonical_sha256(ref_no, usn, student_name, doc_type, issue_date, principal_name, principal_date):
    payload = "|".join(
        [
            Config.HASH_SALT,
            (ref_no or "").strip(),
            (usn or "").strip().upper(),
            (student_name or "").strip(),
            (doc_type or "").strip(),
            (issue_date or "").strip(),
            (principal_name or "").strip(),
            (principal_date or "").strip(),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_marks_rows(academic_records, extra_details=None):
    rows = []
    subjects = (extra_details or {}).get("subjects")
    if isinstance(subjects, list) and subjects:
        for subj in subjects:
            code = escape_latex(subj.get("code", ""))
            name = escape_latex(subj.get("name", ""))
            mx = escape_latex(subj.get("max", 100))
            obt = escape_latex(subj.get("obtained", 0))
            res = escape_latex(subj.get("result", "Pass"))
            rows.append(f"{code} & {name} & {mx} & {obt} & {res} \\\\")
        return "\n".join(rows)

    if academic_records:
        for rec in academic_records:
            code = escape_latex(f"SEM-{rec['semester']}")
            name = escape_latex(f"Semester {rec['semester']} ({rec['academic_year']}) - Credits: {rec['credits_earned']}")
            mx = escape_latex("10.00")
            obt = escape_latex(f"{rec['sgpa']}")
            res = escape_latex(rec["result_status"])
            rows.append(f"{code} & {name} & {mx} & {obt} & {res} \\\\")
        return "\n".join(rows)

    return r"ALL & Academic Standing Verified & 10.00 & -- & Pursuing \\"


def build_marks_summary(academic_records):
    if not academic_records:
        return "Academic records verified by GECM Examination Cell."
    latest = academic_records[-1]
    return f"Latest Sem: {latest['semester']} | SGPA: {latest['sgpa']} | CGPA: {latest['cgpa']} | Status: {latest['result_status']}"


def _write_data_tex(dest_dir, vars_map):
    lines = ["% Auto-generated certificate data.tex"]
    for key, val in vars_map.items():
        safe_val = val if key == "MarksRows" else escape_latex(val)
        lines.append(f"\\newcommand{{\\{key}}}{{{safe_val}}}")
    with open(os.path.join(dest_dir, "data.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def generate_certificate(
    application_id,
    actor_user_id=None,
    strict_latex=False,
    remarks="Digitally verified and authorized by Principal.",
    signature_ref=None,
    signature_method=None,
):
    cert_dir = os.path.join(Config.BASE_DIR if hasattr(Config, "BASE_DIR") else os.path.abspath(os.path.join(os.path.dirname(__file__), "..")), "certificate")
    template_src = os.path.join(cert_dir, "certificate_template.tex")
    logo_src = os.path.join(cert_dir, "logo.png")
    vtu_logo_src = os.path.join(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")), "static", "images", "vtu_logo.jpg")

    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT da.*, dt.code AS doc_code, dt.name AS doc_name,
                       s.id AS student_id, s.user_id AS student_user_id, s.usn,
                       s.full_name AS student_name, s.email AS student_email, s.parent_name, s.parent_rel,
                       s.semester, s.academic_year, s.college_name, s.admission_year,
                       s.dob, s.gender, d.code AS dept_code, d.name AS dept_name
                FROM document_applications da
                JOIN document_types dt ON dt.id = da.document_type_id
                JOIN students s ON s.id = da.student_id
                JOIN departments d ON d.id = da.department_id
                WHERE da.id = %s
                """,
                (application_id,),
            )
            app = cursor.fetchone()
            if not app:
                return False, "Application not found."
            if (app["status"] or "").lower() != "admin_verified":
                return False, "Refused: Certificate generation requires ADMIN_VERIFIED status prior to Principal final digital verification."

            cursor.execute("SELECT id FROM issued_documents WHERE application_id = %s", (application_id,))
            if cursor.fetchone():
                return False, "Certificate already issued for this application."

            cursor.execute(
                """
                SELECT ha.decided_at, u.full_name AS hod_name
                FROM hod_approvals ha
                JOIN users u ON u.id = ha.hod_user_id
                WHERE ha.application_id = %s AND ha.decision = 'approved'
                ORDER BY ha.decided_at DESC LIMIT 1
                """,
                (application_id,),
            )
            hod_row = cursor.fetchone()

            cursor.execute(
                """
                SELECT pa.decided_at, pa.principal_user_id, u.full_name AS principal_name
                FROM principal_approvals pa
                JOIN users u ON u.id = pa.principal_user_id
                WHERE pa.application_id = %s AND pa.decision = 'approved'
                ORDER BY pa.decided_at DESC LIMIT 1
                """,
                (application_id,),
            )
            pri_row = cursor.fetchone()

            latex_doc_type, ref_code = DOC_CODE_TO_LATEX.get(app["doc_code"], ("bonafide", "BON"))
            year_str = datetime.now().strftime("%Y")
            cursor.execute("SELECT COUNT(*) AS cnt FROM issued_documents")
            seq = (cursor.fetchone()["cnt"] or 0) + 1
            ref_no = f"GECM/{year_str}/{ref_code}/{seq:04d}"

            alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
            verify_id = "VID-" + "".join(secrets.choice(alphabet) for _ in range(10))
            verify_url = f"{Config.BASE_URL.rstrip('/')}/verify/{verify_id}"

            issue_date_str = datetime.now().strftime("%d %B %Y")
            hod_name = hod_row["hod_name"] if hod_row else "Head of Department"
            hod_date_str = hod_row["decided_at"].strftime("%d %b %Y, %H:%M IST") if hod_row else issue_date_str
            principal_name = pri_row["principal_name"] if pri_row else "Principal, GECM"
            principal_date_dt = pri_row["decided_at"] if pri_row else datetime.now()
            principal_date_str = principal_date_dt.strftime("%d %b %Y, %H:%M IST")

            sha_hash = compute_canonical_sha256(
                ref_no,
                app["usn"],
                app["student_name"],
                app["doc_name"],
                issue_date_str,
                principal_name,
                principal_date_str,
            )

            principal_verify_dt = datetime.now()
            principal_verify_time = principal_verify_dt.strftime("%d %b %Y, %H:%M IST")
            sig_ref = signature_ref or ("SIG-" + sha_hash[:16].upper())
            sig_method = signature_method or "HMAC-SHA256-ELECTRONIC-APPROVAL"

            extra = {}
            if app.get("additional_details"):
                try:
                    extra = json.loads(app["additional_details"]) if isinstance(app["additional_details"], str) else app["additional_details"]
                except Exception:
                    extra = {}

            cursor.execute(
                "SELECT * FROM academic_records WHERE student_id = %s ORDER BY semester ASC",
                (app["student_id"],),
            )
            academic_records = cursor.fetchall()

            marks_rows = build_marks_rows(academic_records, extra)
            marks_summary = build_marks_summary(academic_records)

            rel_default = "D/o" if (app.get("gender") or "").lower() == "female" else "S/o"
            vars_map = {
                "DocType": latex_doc_type,
                "RefNo": ref_no,
                "IssueDate": issue_date_str,
                "ApplicationID": app["application_uid"],
                "StudentName": app["student_name"],
                "ParentName": app.get("parent_name") or extra.get("parent_name") or "Guardian",
                "ParentRel": app.get("parent_rel") or rel_default,
                "USN": app["usn"],
                "Branch": app["dept_name"],
                "Semester": str(app["semester"]),
                "AcademicYear": app["academic_year"],
                "Purpose": app["purpose"],
                "StudyFrom": str(extra.get("study_from") or app["admission_year"]),
                "StudyTo": str(extra.get("study_to") or (int(app["admission_year"]) + 4)),
                "DateOfLeaving": str(extra.get("date_of_leaving") or issue_date_str),
                "Conduct": str(extra.get("conduct") or "Good"),
                "Remarks": str(extra.get("remarks") or "No dues pending"),
                "MarksRows": marks_rows,
                "MarksSummary": marks_summary,
                "HODName": hod_name,
                "HODDate": hod_date_str,
                "PrincipalName": principal_name,
                "PrincipalDate": principal_date_str,
                "PrincipalVerifyTime": principal_verify_time,
                "SignatureRef": sig_ref,
                "VerifyID": verify_id,
                "VerifyURL": verify_url,
                "SHAHash": sha_hash,
            }

            pdf_rel = f"certificates/{app['application_uid']}_{verify_id}.pdf"
            pdf_abs = os.path.join(Config.GENERATED_DOCUMENTS_FOLDER, pdf_rel)
            os.makedirs(os.path.dirname(pdf_abs), exist_ok=True)
            qr_rel, qr_abs, _ = generate_qr_code(verify_id, app["application_uid"])

            tmp_dir = tempfile.mkdtemp(prefix="gecm_cert_")
            try:
                _write_data_tex(tmp_dir, vars_map)
                shutil.copy2(template_src, os.path.join(tmp_dir, "certificate_template.tex"))
                if os.path.exists(logo_src):
                    shutil.copy2(logo_src, os.path.join(tmp_dir, "logo.png"))
                if os.path.exists(vtu_logo_src):
                    shutil.copy2(vtu_logo_src, os.path.join(tmp_dir, "vtu_logo.jpg"))

                try:
                    proc = subprocess.run(
                        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "certificate_template.tex"],
                        cwd=tmp_dir,
                        capture_output=True,
                        text=True,
                        timeout=45,
                    )
                    if proc.returncode != 0:
                        log_file = os.path.join(tmp_dir, "certificate_template.log")
                        log_tail = ""
                        if os.path.exists(log_file):
                            with open(log_file, "r", encoding="utf-8", errors="replace") as lf:
                                log_tail = lf.read()[-1500:]
                        err_msg = f"pdflatex failed (code {proc.returncode}): {log_tail or proc.stderr}"
                        log_app_error("pdflatex_compile", RuntimeError(err_msg[:500]))
                        cursor.execute(
                            "UPDATE document_applications SET generation_error = %s WHERE id = %s",
                            (err_msg[:1000], application_id),
                        )
                        return False, "LaTeX compilation failed. Admin can retry generation."

                    generated_pdf = os.path.join(tmp_dir, "certificate_template.pdf")
                    shutil.copy2(generated_pdf, pdf_abs)
                except FileNotFoundError as exc:
                    if strict_latex:
                        err_msg = "pdflatex binary not installed on server."
                        log_app_error("pdflatex_missing", exc)
                        cursor.execute(
                            "UPDATE document_applications SET generation_error = %s WHERE id = %s",
                            (err_msg, application_id),
                        )
                        return False, err_msg
                    get_logger().warning("pdflatex not found on host; using ReportLab PDF renderer for %s", app["application_uid"])
                    generate_certificate_pdf(
                        app,
                        academic_records,
                        ref_no,
                        verify_id,
                        qr_abs,
                        pdf_abs,
                        sha256_hash=sha_hash,
                        hod_name=hod_name,
                        hod_date_str=hod_date_str,
                        principal_name=principal_name,
                        principal_date_str=principal_date_str,
                        principal_verify_time=principal_verify_time,
                        signature_ref=sig_ref,
                    )
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

            issuer_id = actor_user_id or (pri_row["principal_user_id"] if pri_row else None)
            if not issuer_id:
                cursor.execute("SELECT id FROM users WHERE role IN ('admin','principal') AND is_active = 1 LIMIT 1")
                u_row = cursor.fetchone()
                issuer_id = u_row["id"] if u_row else 1

            pdf_file_hash = compute_file_sha256(pdf_abs) if os.path.exists(pdf_abs) else None

            cursor.execute(
                """
                INSERT INTO issued_documents
                    (application_id, student_id, document_type_id, issued_by_admin_id,
                     certificate_number, verification_id, file_path, qr_code_path, sha256_hash, pdf_file_hash,
                     digital_signature_ref, digital_signature_method, principal_verified_at, is_auto_generated)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
                """,
                (
                    application_id,
                    app["student_id"],
                    app["document_type_id"],
                    issuer_id,
                    ref_no,
                    verify_id,
                    pdf_rel,
                    qr_rel,
                    sha_hash,
                    pdf_file_hash,
                    sig_ref,
                    sig_method,
                    principal_verify_dt,
                ),
            )
            issued_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO principal_final_verifications
                    (application_id, principal_user_id, decision, remarks, signature_ref, signature_method)
                VALUES (%s, %s, 'verified', %s, %s, %s)
                """,
                (application_id, issuer_id, remarks, sig_ref, sig_method),
            )

            cursor.execute(
                """
                INSERT INTO certificate_verifications
                    (verification_id, issued_document_id, certificate_number, student_name,
                     masked_usn, document_type_name, college_name, issue_date, issue_date_str,
                     hod_name, hod_date_str, principal_name, principal_date_str,
                     sha256_hash, pdf_file_hash, principal_approved_at, is_valid)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
                """,
                (
                    verify_id,
                    issued_id,
                    ref_no,
                    app["student_name"],
                    mask_usn(app["usn"]),
                    app["doc_name"],
                    app["college_name"],
                    date.today(),
                    issue_date_str,
                    hod_name,
                    hod_date_str,
                    principal_name,
                    principal_date_str,
                    sha_hash,
                    pdf_file_hash,
                    principal_date_dt,
                ),
            )

            cursor.execute(
                """
                UPDATE document_applications
                SET status = 'issued', current_stage = 'document_issued', generation_error = NULL
                WHERE id = %s
                """,
                (application_id,),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, previous_status, new_status, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'principal_final_verification', 'admin_verified', 'principal_digitally_verified', 'principal_digitally_verified', %s, 'principal', %s)
                """,
                (
                    application_id,
                    issuer_id,
                    f"{remarks} (Seal: {sig_ref})",
                ),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, previous_status, new_status, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'document_issued', 'principal_digitally_verified', 'issued', 'issued', %s, 'principal', %s)
                """,
                (
                    application_id,
                    issuer_id,
                    f"Certificate digitally verified and issued (Ref: {ref_no}, Verify ID: {verify_id}).",
                ),
            )

            if app["student_user_id"]:
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, application_id, title, message)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        app["student_user_id"],
                        application_id,
                        f"Certificate Issued: {app['doc_name']}",
                        f"Your {app['doc_name']} ({ref_no}) has been issued and is ready to download.",
                    ),
                )
        finally:
            cursor.close()

    from services.audit_service import record_audit_log
    from services.email_service import send_email_async
    record_audit_log(issuer_id, "admin", "CERTIFICATE_ISSUED", application_id, f"Ref={ref_no}, VerifyID={verify_id}")
    if app.get("student_email"):
        send_email_async(
            app["student_email"],
            f"Certificate Issued: {app['doc_name']} ({ref_no})",
            f"Hello {app['student_name']},\n\nYour {app['doc_name']} has been issued (Verify ID: {verify_id}). The QR-secured PDF is attached.",
            attachment_path=pdf_abs,
        )
    return True, f"Certificate generated and issued (Ref: {ref_no}, Verify ID: {verify_id})."
