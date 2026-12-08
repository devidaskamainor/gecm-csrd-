import json
import secrets
from datetime import datetime
from database.db_connection import get_db_connection, query_all, query_one
from services.notification_service import create_notification


def generate_application_uid():
    year = datetime.now().strftime("%Y")
    suffix = secrets.token_hex(3).upper()
    return f"APP-{year}-{suffix}"


def submit_application(student, document_type_id, purpose, additional_details=None, supporting_doc_path=None):
    app_uid = generate_application_uid()
    details_json = json.dumps(additional_details or {})

    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                INSERT INTO document_applications
                    (application_uid, student_id, department_id, document_type_id,
                     purpose, additional_details, supporting_doc_path, status, current_stage)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'submitted', 'hod_review')
                """,
                (
                    app_uid,
                    student["id"],
                    student["department_id"],
                    document_type_id,
                    purpose,
                    details_json,
                    supporting_doc_path,
                ),
            )
            app_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'submitted', 'submitted', %s, 'student', %s)
                """,
                (app_id, student["user_id"], f"Application submitted for {purpose}"),
            )

            cursor.execute("SELECT name FROM document_types WHERE id = %s", (document_type_id,))
            dt_row = cursor.fetchone()
            doc_name = dt_row["name"] if dt_row else "Document"

            cursor.execute(
                "SELECT id FROM users WHERE role = 'hod' AND department_id = %s AND is_active = 1",
                (student["department_id"],),
            )
            hod_users = cursor.fetchall()
            for hod in hod_users:
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, application_id, title, message)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        hod["id"],
                        app_id,
                        f"New {doc_name} Request",
                        f"{student['full_name']} ({student['usn']}) submitted application {app_uid}.",
                    ),
                )
        finally:
            cursor.close()

    from services.audit_service import record_audit_log
    record_audit_log(student["user_id"], "student", "APPLICATION_SUBMITTED", app_id, f"Submitted {app_uid}")
    return app_id, app_uid


def resubmit_returned_application(application_id, student, purpose, additional_details=None, supporting_doc_path=None):
    details_json = json.dumps(additional_details or {})
    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT id, application_uid, status, returned_to_stage
                FROM document_applications
                WHERE id = %s AND student_id = %s
                """,
                (application_id, student["id"]),
            )
            app = cursor.fetchone()
            if not app or app["status"] != "returned_for_clarification":
                return False, "Only returned applications can be resubmitted."

            next_stage = app["returned_to_stage"] or "hod_review"
            if next_stage not in ("hod_review", "principal_approval"):
                next_stage = "hod_review"
            next_status = "hod_approved" if next_stage == "principal_approval" else "submitted"

            if supporting_doc_path:
                cursor.execute(
                    """
                    UPDATE document_applications
                    SET purpose = %s, additional_details = %s, supporting_doc_path = %s,
                        status = %s, current_stage = %s, returned_to_stage = NULL
                    WHERE id = %s
                    """,
                    (purpose, details_json, supporting_doc_path, next_status, next_stage, application_id),
                )
            else:
                cursor.execute(
                    """
                    UPDATE document_applications
                    SET purpose = %s, additional_details = %s,
                        status = %s, current_stage = %s, returned_to_stage = NULL
                    WHERE id = %s
                    """,
                    (purpose, details_json, next_status, next_stage, application_id),
                )

            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, %s, %s, %s, 'student', %s)
                """,
                (
                    application_id,
                    next_stage,
                    next_status,
                    student["user_id"],
                    f"Student updated and resubmitted clarification: {purpose}",
                ),
            )
            return True, "Application resubmitted successfully."
        finally:
            cursor.close()


def get_application_detail(application_id):
    app = query_one(
        """
        SELECT da.*, dt.code AS doc_code, dt.name AS doc_name, dt.processing_days,
               s.usn, s.full_name AS student_name, s.email AS student_email,
               s.mobile AS student_mobile, s.semester, s.academic_year,
               s.college_name, s.admission_year, s.dob, s.gender, s.address, s.user_id AS student_user_id,
               d.code AS dept_code, d.name AS dept_name,
               idocs.id AS issued_doc_id, idocs.certificate_number, idocs.verification_id,
               idocs.file_path AS issued_file_path, idocs.qr_code_path, idocs.issued_at
        FROM document_applications da
        JOIN document_types dt ON dt.id = da.document_type_id
        JOIN students s ON s.id = da.student_id
        JOIN departments d ON d.id = da.department_id
        LEFT JOIN issued_documents idocs ON idocs.application_id = da.id
        WHERE da.id = %s
        """,
        (application_id,),
    )
    if not app:
        return None, [], []

    if app.get("additional_details") and isinstance(app["additional_details"], str):
        try:
            app["additional_details_dict"] = json.loads(app["additional_details"])
        except Exception:
            app["additional_details_dict"] = {}
    else:
        app["additional_details_dict"] = app.get("additional_details") or {}

    history = query_all(
        """
        SELECT ash.*, u.full_name AS actor_name, u.username AS actor_username
        FROM application_status_history ash
        JOIN users u ON u.id = ash.action_by_user_id
        WHERE ash.application_id = %s
        ORDER BY ash.created_at ASC, ash.id ASC
        """,
        (application_id,),
    )

    stages = build_tracker_stages(app, history)
    return app, history, stages


def build_tracker_stages(app, history):
    status = app["status"]
    current_stage = app["current_stage"]

    history_by_stage = {}
    for h in history:
        history_by_stage[h["stage"]] = h

    stage_defs = [
        ("submitted", "Student Submitted", "Student"),
        ("hod_review", "HOD Approved", "Head of Department"),
        ("principal_approval", "Principal First Approval", "Principal"),
        ("admin_processing", "Admin Office Verified", "Admin Staff"),
        ("principal_final_verification", "Principal Final Digital Verification", "Principal"),
        ("document_issued", "Document Issued", "Principal / System"),
    ]

    stage_order = [s[0] for s in stage_defs]
    rejected_stage = None
    if status == "hod_rejected":
        rejected_stage = "hod_review"
    elif status == "principal_rejected":
        rejected_stage = "principal_approval"

    result = []
    for idx, (key, label, authority) in enumerate(stage_defs):
        h_entry = history_by_stage.get(key)
        state = "pending"

        if status == "issued":
            state = "completed"
        elif rejected_stage:
            rej_idx = stage_order.index(rejected_stage)
            if idx < rej_idx:
                state = "completed"
            elif idx == rej_idx:
                state = "rejected"
            else:
                state = "blocked"
        elif status == "returned_for_clarification":
            ret_target = app.get("returned_to_stage") or "hod_review"
            if key == "submitted":
                state = "completed"
            elif key == "principal_approval":
                state = "returned"
            elif key == ret_target:
                state = "current"
            else:
                state = "pending"
        else:
            if key == "submitted":
                state = "completed"
            elif current_stage in stage_order:
                curr_idx = stage_order.index(current_stage)
                if idx < curr_idx:
                    state = "completed"
                elif idx == curr_idx:
                    state = "current"
                else:
                    state = "pending"

        result.append(
            {
                "key": key,
                "label": label,
                "authority": h_entry["actor_name"] if h_entry else authority,
                "timestamp": h_entry["created_at"] if h_entry else None,
                "remarks": h_entry["remarks"] if h_entry else None,
                "state": state,
            }
        )
    return result
