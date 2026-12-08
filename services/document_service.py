import base64
import hashlib
import hmac
import io
import os
import secrets
from datetime import datetime, date
import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph
from config import Config
from database.db_connection import get_db_connection, query_one, query_all
from services.security import mask_usn, save_uploaded_file


def compute_file_sha256(file_path):
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_bytes_sha256(data_bytes):
    return hashlib.sha256(data_bytes).hexdigest()


def compute_certificate_hash(usn, certificate_id, document_type, principal_approved_at, student_name=""):
    ts_str = (
        principal_approved_at.isoformat()
        if hasattr(principal_approved_at, "isoformat")
        else str(principal_approved_at or "")
    )
    canonical_payload = "|".join(
        [
            Config.HASH_SALT,
            (certificate_id or "").strip().upper(),
            (usn or "").strip().upper(),
            (student_name or "").strip(),
            (document_type or "").strip(),
            ts_str.strip(),
        ]
    )
    return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()


def generate_qr_base64(verification_url):
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=6,
        border=2,
    )
    qr.add_data(verification_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#102a43", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def generate_qr_code(verification_id, filename_prefix):
    qr_dir = os.path.join(Config.GENERATED_DOCUMENTS_FOLDER, "qr")
    os.makedirs(qr_dir, exist_ok=True)
    verify_url = f"{Config.BASE_URL.rstrip('/')}/verify/{verification_id}"
    img = qrcode.make(verify_url)
    qr_rel = f"qr/{filename_prefix}_{verification_id}.png"
    qr_abs = os.path.join(Config.GENERATED_DOCUMENTS_FOLDER, qr_rel)
    img.save(qr_abs)
    return qr_rel, qr_abs, verify_url


def generate_certificate_pdf(
    app,
    academic_records,
    certificate_number,
    verification_id,
    qr_abs_path,
    output_abs_path,
    sha256_hash=None,
    hod_name="Head of Department",
    hod_date_str=None,
    principal_name="Principal, GECM",
    principal_date_str=None,
    principal_verify_time=None,
    signature_ref=None,
):
    os.makedirs(os.path.dirname(output_abs_path), exist_ok=True)
    c = canvas.Canvas(output_abs_path, pagesize=A4)
    width, height = A4

    # Outer navy & inner gold border (matching reference PDF)
    c.setStrokeColor(colors.HexColor("#142F7B"))
    c.setLineWidth(2.2)
    c.rect(12 * mm, 12 * mm, width - 24 * mm, height - 24 * mm)
    c.setStrokeColor(colors.HexColor("#B8860B"))
    c.setLineWidth(0.9)
    c.rect(15 * mm, 15 * mm, width - 30 * mm, height - 30 * mm)

    # Faint diagonal GECM watermark
    c.saveState()
    c.translate(width / 2, height / 2 - 10 * mm)
    c.rotate(42)
    c.setFillColor(colors.HexColor("#E8EEF7"))
    c.setFont("Helvetica-Bold", 78)
    c.drawCentredString(0, 0, "GECM")
    c.restoreState()

    # Clean White Header with Logo on Left + Centered Institutional Titles
    logo_path = os.path.join(
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..")),
        "certificate",
        "logo.png",
    )
    if not os.path.exists(logo_path):
        logo_path = os.path.join(
            os.path.abspath(os.path.join(os.path.dirname(__file__), "..")),
            "static",
            "images",
            "karnataka_logo.jpg",
        )
    if os.path.exists(logo_path):
        c.drawImage(
            logo_path,
            22 * mm,
            height - 43 * mm,
            width=22 * mm,
            height=22 * mm,
            preserveAspectRatio=True,
            mask="auto",
        )

    vtu_logo_path = os.path.join(
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..")),
        "static",
        "images",
        "vtu_logo.jpg",
    )
    if os.path.exists(vtu_logo_path):
        c.drawImage(
            vtu_logo_path,
            width - 44 * mm,
            height - 43 * mm,
            width=22 * mm,
            height=22 * mm,
            preserveAspectRatio=True,
            mask="auto",
        )

    center_x = width / 2
    c.setFillColor(colors.HexColor("#B8860B"))
    c.setFont("Helvetica-Bold", 8.5)
    c.drawCentredString(center_x, height - 22.5 * mm, "GOVERNMENT OF KARNATAKA")
    c.drawCentredString(center_x, height - 26.5 * mm, "DEPARTMENT OF TECHNICAL EDUCATION,")
    c.setFillColor(colors.HexColor("#142F7B"))
    c.setFont("Times-Bold", 17)
    c.drawCentredString(center_x, height - 32.5 * mm, "GOVERNMENT ENGINEERING COLLEGE")
    c.setFillColor(colors.HexColor("#222222"))
    c.setFont("Times-Roman", 10)
    c.drawCentredString(center_x, height - 37.8 * mm, "Mosalehosahalli, Hassan, Karnataka-573212")
    c.setFont("Times-Italic", 8.5)
    c.drawCentredString(center_x, height - 42.5 * mm, "(Affiliated to Visvesvaraya Technological University, Belagavi)")

    # Crisp horizontal navy rule
    c.setStrokeColor(colors.HexColor("#142F7B"))
    c.setLineWidth(1.3)
    c.line(20 * mm, height - 47 * mm, width - 20 * mm, height - 47 * mm)

    # Ref. No., Date, Application ID
    issue_date_str = datetime.now().strftime("%d %B %Y")
    c.setFillColor(colors.HexColor("#111111"))
    c.setFont("Times-Bold", 10)
    c.drawString(20 * mm, height - 55 * mm, "Ref. No.: ")
    c.setFont("Times-Roman", 10)
    c.drawString(36 * mm, height - 55 * mm, certificate_number)

    date_w = c.stringWidth(issue_date_str, "Times-Roman", 10)
    c.setFont("Times-Bold", 10)
    c.drawRightString(width - 20 * mm - date_w - 1.5 * mm, height - 55 * mm, "Date:")
    c.setFont("Times-Roman", 10)
    c.drawRightString(width - 20 * mm, height - 55 * mm, issue_date_str)

    c.setFont("Times-Bold", 10)
    c.drawString(20 * mm, height - 60.5 * mm, "Application ID: ")
    c.setFont("Times-Roman", 10)
    c.drawString(47 * mm, height - 60.5 * mm, app["application_uid"])

    # Underlined Document Title
    doc_title = app["doc_name"].upper()
    c.setFillColor(colors.HexColor("#142F7B"))
    c.setFont("Times-Bold", 13.5)
    c.drawCentredString(width / 2, height - 74 * mm, doc_title)
    title_w = c.stringWidth(doc_title, "Times-Bold", 13.5)
    c.setStrokeColor(colors.HexColor("#142F7B"))
    c.setLineWidth(0.9)
    c.line((width - title_w) / 2, height - 75.5 * mm, (width + title_w) / 2, height - 75.5 * mm)

    # Wrapped Body Text using Platypus Paragraph (never overflows borders!)
    styles = getSampleStyleSheet()
    body_style = ParagraphStyle(
        "CertBody",
        parent=styles["Normal"],
        fontName="Times-Roman",
        fontSize=11,
        leading=17,
        textColor=colors.HexColor("#111111"),
    )

    doc_code = app["doc_code"]
    student_name = app["student_name"]
    parent_name = app.get("parent_name") or "Guardian"
    parent_rel = app.get("parent_rel") or ("D/o" if (app.get("gender") or "").lower() == "female" else "S/o")
    usn = app["usn"]
    dept_name = app["dept_name"]
    semester = app["semester"]
    acad_year = app["academic_year"]
    adm_year = app["admission_year"]
    purpose = app["purpose"]

    if doc_code == "BONAFIDE":
        body_html = (
            f"This is to certify that <b>{student_name}</b>, {parent_rel} <b>{parent_name}</b>, bearing USN <b>{usn}</b>, "
            f"is a bonafide student of this institution, studying in Semester <b>{semester}</b> of B.E. in <b>{dept_name}</b> "
            f"during the academic year <b>{acad_year}</b>.<br/><br/>"
            f"This certificate is issued on the request of the student for the purpose of <b>{purpose}</b>."
        )
    elif doc_code == "STUDY":
        body_html = (
            f"This is to certify that <b>{student_name}</b>, {parent_rel} <b>{parent_name}</b>, bearing USN <b>{usn}</b>, "
            f"is a regular student of this institution studying <b>{dept_name}</b> (Semester <b>{semester}</b>) "
            f"during the academic year <b>{acad_year}</b> (Admission in the year <b>{adm_year}</b>).<br/><br/>"
            f"His/Her conduct and academic progress during the period of study have been satisfactory.<br/>"
            f"Purpose stated: <b>{purpose}</b>."
        )
    elif doc_code == "TRANSFER":
        body_html = (
            f"This is to certify that <b>{student_name}</b>, {parent_rel} <b>{parent_name}</b>, bearing USN <b>{usn}</b>, "
            f"was a student of <b>{dept_name}</b> (Last Semester Attended: <b>{semester}</b>, Admission Year: <b>{adm_year}</b>).<br/><br/>"
            f"<b>Conduct &amp; Character:</b> Good &nbsp;&nbsp;|&nbsp;&nbsp; <b>Dues Cleared:</b> Verified<br/>"
            f"<b>Reason for Leaving / Purpose:</b> {purpose}."
        )
    else:
        body_html = (
            f"Official Statement of Academic Marks / Grade Summary for <b>{student_name}</b> ({parent_rel} {parent_name}), "
            f"bearing USN <b>{usn}</b>, Department of <b>{dept_name}</b>, Semester <b>{semester}</b> ({acad_year}).<br/>"
            f"<b>Purpose:</b> {purpose}."
        )

    p = Paragraph(body_html, body_style)
    avail_w = width - 40 * mm
    _, p_h = p.wrap(avail_w, 90 * mm)
    p.drawOn(c, 20 * mm, height - 86 * mm - p_h)

    y = height - 92 * mm - p_h
    if academic_records and doc_code == "MARKS_CARD":
        c.setFillColor(colors.HexColor("#F0F4FA"))
        c.rect(20 * mm, y - 6 * mm, avail_w, 7.5 * mm, fill=1, stroke=1)
        c.setFillColor(colors.HexColor("#142F7B"))
        c.setFont("Helvetica-Bold", 9)
        c.drawString(23 * mm, y - 3.5 * mm, "Sem")
        c.drawString(40 * mm, y - 3.5 * mm, "Academic Year")
        c.drawString(82 * mm, y - 3.5 * mm, "SGPA")
        c.drawString(106 * mm, y - 3.5 * mm, "CGPA")
        c.drawString(130 * mm, y - 3.5 * mm, "Credits")
        c.drawString(158 * mm, y - 3.5 * mm, "Status")
        y -= 7.5 * mm
        c.setFont("Helvetica", 9)
        c.setFillColor(colors.HexColor("#222222"))
        for rec in academic_records[:6]:
            c.rect(20 * mm, y - 5.5 * mm, avail_w, 7 * mm, fill=0, stroke=1)
            c.drawString(23 * mm, y - 3.5 * mm, str(rec["semester"]))
            c.drawString(40 * mm, y - 3.5 * mm, str(rec["academic_year"]))
            c.drawString(82 * mm, y - 3.5 * mm, str(rec["sgpa"]))
            c.drawString(106 * mm, y - 3.5 * mm, str(rec["cgpa"]))
            c.drawString(130 * mm, y - 3.5 * mm, str(rec["credits_earned"]))
            c.drawString(158 * mm, y - 3.5 * mm, str(rec["result_status"]))
            y -= 7 * mm

    # Bottom QR + Verify this certificate + Verification ID + SHA-256
    qr_y = 30 * mm
    if qr_abs_path and os.path.exists(qr_abs_path):
        c.drawImage(qr_abs_path, 23 * mm, qr_y, width=26 * mm, height=26 * mm)

    vx = 56 * mm
    c.setFillColor(colors.HexColor("#142F7B"))
    c.setFont("Times-Bold", 10)
    c.drawString(vx, qr_y + 21 * mm, "Verify this certificate")
    c.setFillColor(colors.HexColor("#222222"))
    c.setFont("Times-Roman", 8.8)
    c.drawString(vx, qr_y + 16 * mm, "Scan the QR code or visit the portal and enter the Verification ID.")
    c.setFont("Times-Bold", 8.8)
    c.drawString(vx, qr_y + 10.5 * mm, "Verification ID: ")
    c.setFont("Courier", 8.8)
    c.drawString(vx + 27 * mm, qr_y + 10.5 * mm, verification_id)
    if sha256_hash:
        c.setFont("Times-Bold", 8.2)
        c.drawString(vx, qr_y + 5 * mm, "SHA-256: ")
        c.setFont("Courier", 7.2)
        c.drawString(vx + 16 * mm, qr_y + 5 * mm, sha256_hash)

    # Right-Side Principal Authorized Digital Verification Block
    sig_x = 122 * mm
    sig_y = 60 * mm
    sig_w = width - 20 * mm - sig_x
    sig_h = 24 * mm
    c.saveState()
    c.setFillColor(colors.HexColor("#F8FAFC"))
    c.setStrokeColor(colors.HexColor("#142F7B"))
    c.setLineWidth(0.8)
    c.roundRect(sig_x, sig_y, sig_w, sig_h, 2 * mm, fill=1, stroke=1)
    c.setFillColor(colors.HexColor("#142F7B"))
    c.setFont("Helvetica-Bold", 7.8)
    c.drawRightString(sig_x + sig_w - 3 * mm, sig_y + sig_h - 4.5 * mm, "AUTHORIZED ELECTRONIC VERIFICATION")
    c.setFillColor(colors.HexColor("#111111"))
    c.setFont("Times-Bold", 9.5)
    c.drawRightString(sig_x + sig_w - 3 * mm, sig_y + sig_h - 10 * mm, principal_name or "Principal, GECM")
    c.setFont("Times-Roman", 8.2)
    c.drawRightString(sig_x + sig_w - 3 * mm, sig_y + sig_h - 14.2 * mm, "Principal, GEC Mosalehosahalli")
    if principal_verify_time:
        c.setFont("Helvetica", 7.2)
        c.drawRightString(sig_x + sig_w - 3 * mm, sig_y + sig_h - 18.2 * mm, f"Verified: {principal_verify_time}")
    if signature_ref:
        c.setFillColor(colors.HexColor("#0F5757"))
        c.setFont("Courier-Bold", 7.2)
        c.drawRightString(sig_x + sig_w - 3 * mm, sig_y + 2.2 * mm, f"Seal: {signature_ref}")
    c.restoreState()

    # Centered italic footer
    c.setFillColor(colors.HexColor("#333333"))
    c.setFont("Times-Italic", 7.5)
    c.drawCentredString(
        width / 2,
        21 * mm,
        "This is a computer-generated certificate, digitally approved through the GECM Centralized Students Records & Document Issuance Portal.",
    )
    c.drawCentredString(width / 2, 17.5 * mm, "No physical signature is required.")

    c.showPage()
    c.save()


def create_preview_pdf(application_id):
    from services.application_service import get_application_detail

    app, _, _ = get_application_detail(application_id)
    if not app:
        return None, "Application not found."

    academic_records = query_all(
        "SELECT * FROM academic_records WHERE student_id = %s ORDER BY semester ASC",
        (app["student_id"],),
    )
    preview_dir = os.path.join(Config.GENERATED_DOCUMENTS_FOLDER, "previews")
    os.makedirs(preview_dir, exist_ok=True)
    temp_verif_id = f"PREVIEW-{app['application_uid']}"
    _, qr_abs, _ = generate_qr_code(temp_verif_id, "preview")
    pdf_abs = os.path.join(preview_dir, f"preview_{app['application_uid']}.pdf")
    generate_certificate_pdf(
        app,
        academic_records,
        f"{Config.COLLEGE_CODE}/PREVIEW/{app['application_uid']}",
        temp_verif_id,
        qr_abs,
        pdf_abs,
    )
    return pdf_abs, None


def issue_document(application_id, admin_user_id, uploaded_pdf_file=None):
    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT da.*, dt.code AS doc_code, dt.name AS doc_name,
                       s.id AS student_id, s.user_id AS student_user_id, s.usn,
                       s.full_name AS student_name, s.semester, s.academic_year,
                       s.college_name, s.admission_year, s.dob, s.gender,
                       d.code AS dept_code, d.name AS dept_name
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
            if app["status"] != "principal_approved":
                return False, "Blocked: Final Principal approval is required before Admin can issue this document."

            cursor.execute("SELECT id FROM issued_documents WHERE application_id = %s", (application_id,))
            if cursor.fetchone():
                return False, "Document has already been issued for this application."

            cursor.execute(
                """
                SELECT decided_at FROM principal_approvals
                WHERE application_id = %s AND decision = 'approved'
                ORDER BY decided_at DESC LIMIT 1
                """,
                (application_id,),
            )
            pa_row = cursor.fetchone()
            principal_approved_at = pa_row["decided_at"] if pa_row else datetime.now()

            year = datetime.now().strftime("%Y")
            cert_num = f"{Config.COLLEGE_CODE}/CERT/{year}/{secrets.token_hex(3).upper()}"
            verif_id = f"VRF-{secrets.token_hex(5).upper()}"
            sha256_hash = compute_certificate_hash(
                app["usn"], verif_id, app["doc_name"], principal_approved_at, app["student_name"]
            )

            qr_rel, qr_abs, _ = generate_qr_code(verif_id, app["application_uid"])

            is_auto = 1
            if uploaded_pdf_file and uploaded_pdf_file.filename:
                rel_upload, err = save_uploaded_file(
                    uploaded_pdf_file, "issued_uploads", Config.ALLOWED_PDF_EXTENSIONS
                )
                if err:
                    return False, err
                pdf_rel = f"uploaded/{rel_upload}"
                # Store inside generated_documents/uploaded as well for unified serving
                src_abs = os.path.join(Config.UPLOAD_FOLDER, rel_upload)
                dst_abs = os.path.join(Config.GENERATED_DOCUMENTS_FOLDER, pdf_rel)
                os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
                with open(src_abs, "rb") as sf, open(dst_abs, "wb") as df:
                    df.write(sf.read())
                pdf_abs = dst_abs
                is_auto = 0
            else:
                cursor.execute(
                    "SELECT * FROM academic_records WHERE student_id = %s ORDER BY semester ASC",
                    (app["student_id"],),
                )
                academic_records = cursor.fetchall()
                pdf_rel = f"certificates/{app['application_uid']}_{verif_id}.pdf"
                pdf_abs = os.path.join(Config.GENERATED_DOCUMENTS_FOLDER, pdf_rel)
                generate_certificate_pdf(app, academic_records, cert_num, verif_id, qr_abs, pdf_abs, sha256_hash=sha256_hash)

            pdf_file_hash = compute_file_sha256(pdf_abs) if os.path.exists(pdf_abs) else None

            cursor.execute(
                """
                INSERT INTO issued_documents
                    (application_id, student_id, document_type_id, issued_by_admin_id,
                     certificate_number, verification_id, file_path, qr_code_path, sha256_hash, pdf_file_hash, is_auto_generated)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    application_id,
                    app["student_id"],
                    app["document_type_id"],
                    admin_user_id,
                    cert_num,
                    verif_id,
                    pdf_rel,
                    qr_rel,
                    sha256_hash,
                    pdf_file_hash,
                    is_auto,
                ),
            )
            issued_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO certificate_verifications
                    (verification_id, issued_document_id, certificate_number, student_name,
                     masked_usn, document_type_name, college_name, issue_date, sha256_hash, pdf_file_hash, principal_approved_at, is_valid)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
                """,
                (
                    verif_id,
                    issued_id,
                    cert_num,
                    app["student_name"],
                    mask_usn(app["usn"]),
                    app["doc_name"],
                    app["college_name"],
                    date.today(),
                    sha256_hash,
                    pdf_file_hash,
                    principal_approved_at,
                ),
            )

            cursor.execute(
                """
                UPDATE document_applications
                SET status = 'issued', current_stage = 'document_issued'
                WHERE id = %s
                """,
                (application_id,),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'document_issued', 'issued', %s, 'admin', %s)
                """,
                (
                    application_id,
                    admin_user_id,
                    f"Document issued (Certificate No: {cert_num}, Verify ID: {verif_id}).",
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
                        f"Document Issued: {app['doc_name']}",
                        f"Your {app['doc_name']} ({cert_num}) is ready to view and download in My Documents.",
                    ),
                )
            return True, f"Document issued successfully (Certificate No: {cert_num})."
        finally:
            cursor.close()


def verify_certificate_by_id(verification_id):
    vid = (verification_id or "").strip().upper()
    if not vid:
        return None
    record = query_one(
        """
        SELECT cv.verification_id, cv.certificate_number, cv.student_name, cv.masked_usn,
               cv.document_type_name, cv.college_name, cv.issue_date, cv.issue_date_str,
               cv.hod_name AS stored_hod_name, cv.hod_date_str,
               cv.principal_name AS stored_principal_name, cv.principal_date_str,
               cv.sha256_hash, cv.pdf_file_hash, cv.principal_approved_at, cv.is_valid,
               cv.is_revoked, cv.revoked_at, cv.revocation_reason,
               cv.verified_count, cv.last_verified_at,
               idocs.application_id, idocs.file_path, idocs.issued_at,
               da.application_uid, da.submitted_at,
               s.usn AS raw_usn, s.full_name AS student_full_name, d.name AS dept_name, s.semester
        FROM certificate_verifications cv
        JOIN issued_documents idocs ON idocs.id = cv.issued_document_id
        JOIN document_applications da ON da.id = idocs.application_id
        JOIN students s ON s.id = idocs.student_id
        JOIN departments d ON d.id = s.department_id
        WHERE (cv.verification_id = %s OR UPPER(cv.certificate_number) = %s) AND cv.is_valid = 1
        """,
        (vid, vid),
    )
    if record:
        hod_row = query_one(
            """
            SELECT ha.decided_at, u.full_name AS hod_name
            FROM hod_approvals ha
            JOIN users u ON u.id = ha.hod_user_id
            WHERE ha.application_id = %s AND ha.decision = 'approved'
            ORDER BY ha.decided_at DESC LIMIT 1
            """,
            (record["application_id"],),
        )
        pri_row = query_one(
            """
            SELECT pa.decided_at, u.full_name AS principal_name
            FROM principal_approvals pa
            JOIN users u ON u.id = pa.principal_user_id
            WHERE pa.application_id = %s AND pa.decision = 'approved'
            ORDER BY pa.decided_at DESC LIMIT 1
            """,
            (record["application_id"],),
        )
        record["hod_verified_at"] = hod_row["decided_at"] if hod_row else None
        record["hod_name"] = record.get("stored_hod_name") or (hod_row["hod_name"] if hod_row else "Head of Department")
        record["principal_approved_at"] = (
            pri_row["decided_at"] if pri_row else record.get("principal_approved_at")
        )
        record["principal_name"] = record.get("stored_principal_name") or (pri_row["principal_name"] if pri_row else "Principal")

        if record["verification_id"].startswith("VID-"):
            from services.certificate_service import compute_canonical_sha256
            expected_hash = compute_canonical_sha256(
                record["certificate_number"],
                record["raw_usn"],
                record["student_full_name"],
                record["document_type_name"],
                record.get("issue_date_str") or "",
                record["principal_name"],
                record.get("principal_date_str") or "",
            )
        else:
            expected_hash = compute_certificate_hash(
                record["raw_usn"],
                record["verification_id"],
                record["document_type_name"],
                record["principal_approved_at"],
                record["student_full_name"],
            )
        stored_hash = record.get("sha256_hash") or ""
        record["computed_hash"] = expected_hash
        record["is_tamper_free"] = bool(stored_hash and hmac.compare_digest(stored_hash, expected_hash))
        verify_url = f"{Config.BASE_URL.rstrip('/')}/verify/{record['verification_id']}"
        record["qr_b64"] = generate_qr_base64(verify_url)

        with get_db_connection(commit=True) as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    UPDATE certificate_verifications
                    SET verified_count = verified_count + 1, last_verified_at = NOW()
                    WHERE verification_id = %s
                    """,
                    (record["verification_id"],),
                )
            finally:
                cursor.close()
    return record


def verify_certificate_by_pdf_hash(file_hash):
    h = (file_hash or "").strip().lower()
    if not h or len(h) != 64:
        return None
    row = query_one(
        """
        SELECT cv.verification_id
        FROM certificate_verifications cv
        WHERE (cv.pdf_file_hash = %s OR cv.sha256_hash = %s) AND cv.is_valid = 1
        LIMIT 1
        """,
        (h, h),
    )
    if not row:
        return None
    return verify_certificate_by_id(row["verification_id"])


def revoke_certificate(application_id, actor_user_id, actor_role, reason):
    reason = (reason or "").strip()
    if not reason:
        return False, "Revocation reason is required."
    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT idocs.id AS issued_id, idocs.verification_id, idocs.certificate_number,
                       s.user_id AS student_user_id, dt.name AS doc_name
                FROM issued_documents idocs
                JOIN students s ON s.id = idocs.student_id
                JOIN document_types dt ON dt.id = idocs.document_type_id
                WHERE idocs.application_id = %s
                """,
                (application_id,),
            )
            doc = cursor.fetchone()
            if not doc:
                return False, "No issued certificate found for this application."
            cursor.execute("UPDATE issued_documents SET is_revoked = 1 WHERE id = %s", (doc["issued_id"],))
            cursor.execute(
                """
                UPDATE certificate_verifications
                SET is_revoked = 1, revoked_at = NOW(), revocation_reason = %s, revoked_by_user_id = %s
                WHERE issued_document_id = %s
                """,
                (reason[:250], actor_user_id, doc["issued_id"]),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'document_issued', 'revoked', %s, %s, %s)
                """,
                (application_id, actor_user_id, actor_role, f"Certificate {doc['certificate_number']} revoked: {reason}"),
            )
            if doc["student_user_id"]:
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, application_id, title, message)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        doc["student_user_id"],
                        application_id,
                        f"Certificate Revoked: {doc['certificate_number']}",
                        f"Your {doc['doc_name']} has been revoked. Reason: {reason}",
                    ),
                )
        finally:
            cursor.close()
    from services.audit_service import record_audit_log
    record_audit_log(actor_user_id, actor_role, "CERTIFICATE_REVOKED", application_id, reason)
    return True, "Certificate revoked successfully."


def reissue_certificate(application_id, actor_user_id, actor_role, reason="Re-issued by authorized staff"):
    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT id, certificate_number FROM issued_documents WHERE application_id = %s", (application_id,))
            old = cursor.fetchone()
            if old:
                cursor.execute("DELETE FROM certificate_verifications WHERE issued_document_id = %s", (old["id"],))
                cursor.execute("DELETE FROM issued_documents WHERE id = %s", (old["id"],))
            cursor.execute(
                "UPDATE document_applications SET status = 'principal_approved', current_stage = 'admin_processing' WHERE id = %s",
                (application_id,),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'admin_processing', 'reissuing', %s, %s, %s)
                """,
                (application_id, actor_user_id, actor_role, f"Re-issuance initiated: {reason}"),
            )
        finally:
            cursor.close()
    from services.certificate_service import generate_certificate
    from services.audit_service import record_audit_log
    ok, msg = generate_certificate(application_id, actor_user_id)
    record_audit_log(actor_user_id, actor_role, "CERTIFICATE_REISSUED", application_id, f"{reason} -> {msg}")
    return ok, msg
