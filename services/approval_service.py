from database.db_connection import get_db_connection


def hod_decide(application_id, hod_user, decision, remarks=""):
    if decision not in ("approved", "rejected"):
        return False, "Invalid decision."
    remarks = (remarks or "").strip()
    if decision == "rejected" and not remarks:
        return False, "Rejection remarks are required."

    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT da.*, s.user_id AS student_user_id, s.full_name AS student_name, s.usn,
                       s.email AS student_email, dt.name AS doc_name
                FROM document_applications da
                JOIN students s ON s.id = da.student_id
                JOIN document_types dt ON dt.id = da.document_type_id
                WHERE da.id = %s
                FOR UPDATE
                """,
                (application_id,),
            )
            app = cursor.fetchone()
            if not app:
                return False, "Application not found."
            if app["department_id"] != hod_user["department_id"]:
                return False, "Unauthorized: Application belongs to another department."
            if app["status"] not in ("submitted", "returned_for_clarification"):
                return False, "Application is not pending HOD review."
            if (
                app["status"] == "returned_for_clarification"
                and app.get("returned_to_stage") not in (None, "hod_review")
            ):
                return False, "Application was returned to another stage."

            if decision == "approved":
                new_status = "hod_approved"
                new_stage = "principal_approval"
                hist_remark = remarks or "Verified and recommended by HOD."
            else:
                new_status = "hod_rejected"
                new_stage = "rejected"
                hist_remark = remarks

            cursor.execute(
                """
                UPDATE document_applications
                SET status = %s, current_stage = %s, returned_to_stage = NULL
                WHERE id = %s
                """,
                (new_status, new_stage, application_id),
            )
            cursor.execute(
                """
                INSERT INTO hod_approvals (application_id, hod_user_id, decision, remarks)
                VALUES (%s, %s, %s, %s)
                """,
                (application_id, hod_user["id"], decision, hist_remark),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, previous_status, new_status, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'hod_review', %s, %s, %s, %s, 'hod', %s)
                """,
                (application_id, app["status"], new_status, new_status, hod_user["id"], hist_remark),
            )

            # Notify student
            if app["student_user_id"]:
                title = (
                    f"Application {app['application_uid']} Recommended by HOD"
                    if decision == "approved"
                    else f"Application {app['application_uid']} Rejected by HOD"
                )
                msg = (
                    f"Your {app['doc_name']} request has been verified by HOD and forwarded to the Principal."
                    if decision == "approved"
                    else f"Your {app['doc_name']} request was rejected by HOD. Remarks: {hist_remark}"
                )
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, application_id, title, message)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (app["student_user_id"], application_id, title, msg),
                )

            # Notify Principal(s) if approved
            if decision == "approved":
                cursor.execute("SELECT id FROM users WHERE role = 'principal' AND is_active = 1")
                for p in cursor.fetchall():
                    cursor.execute(
                        """
                        INSERT INTO notifications (user_id, application_id, title, message)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            p["id"],
                            application_id,
                            f"Application {app['application_uid']} Awaiting Final Approval",
                            f"HOD recommended {app['doc_name']} for {app['student_name']} ({app['usn']}).",
                        ),
                    )
            return_hod_msg = (
                "Application recommended and forwarded to Principal."
                if decision == "approved"
                else "Application rejected with remarks."
            )
        finally:
            cursor.close()

    from services.audit_service import record_audit_log
    from services.email_service import send_email_async
    record_audit_log(
        hod_user["id"],
        "hod",
        "HOD_APPROVED" if decision == "approved" else "HOD_REJECTED",
        application_id,
        hist_remark,
    )
    if app.get("student_email"):
        subj = f"Application {app['application_uid']} - HOD {'Verified' if decision == 'approved' else 'Rejected'}"
        body = (
            f"Hello {app['student_name']},\n\nYour {app['doc_name']} request ({app['application_uid']}) "
            + ("has been verified by HOD and forwarded to the Principal." if decision == "approved" else f"was rejected by HOD. Remarks: {hist_remark}")
        )
        send_email_async(app["student_email"], subj, body)
    return True, return_hod_msg


def principal_decide(application_id, principal_user, decision, remarks="", returned_to_stage="hod_review"):
    if decision not in ("approved", "rejected", "returned"):
        return False, "Invalid decision."
    remarks = (remarks or "").strip()
    if decision in ("rejected", "returned") and not remarks:
        return False, "Remarks are required for rejection or returning for clarification."
    if decision == "returned" and returned_to_stage not in ("hod_review", "submitted"):
        returned_to_stage = "hod_review"

    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT da.*, s.user_id AS student_user_id, s.full_name AS student_name, s.usn,
                       s.email AS student_email, dt.name AS doc_name
                FROM document_applications da
                JOIN students s ON s.id = da.student_id
                JOIN document_types dt ON dt.id = da.document_type_id
                WHERE da.id = %s
                FOR UPDATE
                """,
                (application_id,),
            )
            app = cursor.fetchone()
            if not app:
                return False, "Application not found."
            if app["status"] != "hod_approved":
                return False, "Only HOD-recommended applications can be decided by the Principal."

            if decision == "approved":
                new_status = "principal_approved"
                new_stage = "admin_processing"
                ret_stage = None
                hist_remark = remarks or "Final approval granted by Principal."
            elif decision == "rejected":
                new_status = "principal_rejected"
                new_stage = "rejected"
                ret_stage = None
                hist_remark = remarks
            else:
                new_status = "returned_for_clarification"
                new_stage = returned_to_stage
                ret_stage = returned_to_stage
                hist_remark = remarks

            cursor.execute(
                """
                UPDATE document_applications
                SET status = %s, current_stage = %s, returned_to_stage = %s
                WHERE id = %s
                """,
                (new_status, new_stage, ret_stage, application_id),
            )
            cursor.execute(
                """
                INSERT INTO principal_approvals
                    (application_id, principal_user_id, decision, remarks, returned_to_stage)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (application_id, principal_user["id"], decision, hist_remark, ret_stage),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, previous_status, new_status, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'principal_approval', %s, %s, %s, %s, 'principal', %s)
                """,
                (application_id, app["status"], new_status, new_status, principal_user["id"], hist_remark),
            )

            # Notify student
            if app["student_user_id"]:
                if decision == "approved":
                    title = f"Application {app['application_uid']} Approved by Principal"
                    msg = f"Your {app['doc_name']} application received final Principal approval and is with Admin for issuance."
                elif decision == "rejected":
                    title = f"Application {app['application_uid']} Rejected by Principal"
                    msg = f"Your {app['doc_name']} application was rejected by Principal. Remarks: {hist_remark}"
                else:
                    title = f"Clarification Requested for {app['application_uid']}"
                    msg = f"Principal returned your {app['doc_name']} application for clarification: {hist_remark}"
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, application_id, title, message)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (app["student_user_id"], application_id, title, msg),
                )

            # Notify Admin(s) on approval, or HOD(s) on return to hod_review
            if decision == "approved":
                cursor.execute("SELECT id FROM users WHERE role = 'admin' AND is_active = 1")
                for adm in cursor.fetchall():
                    cursor.execute(
                        """
                        INSERT INTO notifications (user_id, application_id, title, message)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            adm["id"],
                            application_id,
                            f"Ready for Issuance: {app['application_uid']}",
                            f"Principal approved {app['doc_name']} for {app['student_name']} ({app['usn']}).",
                        ),
                    )
            elif decision == "returned" and returned_to_stage == "hod_review":
                cursor.execute(
                    "SELECT id FROM users WHERE role = 'hod' AND department_id = %s AND is_active = 1",
                    (app["department_id"],),
                )
                for hod in cursor.fetchall():
                    cursor.execute(
                        """
                        INSERT INTO notifications (user_id, application_id, title, message)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            hod["id"],
                            application_id,
                            f"Returned for Clarification: {app['application_uid']}",
                            f"Principal returned {app['doc_name']} ({app['usn']}) to HOD review: {hist_remark}",
                        ),
                    )

            if decision == "approved":
                cursor.execute("SELECT id FROM users WHERE role = 'admin' AND is_active = 1")
                for adm in cursor.fetchall():
                    cursor.execute(
                        """
                        INSERT INTO notifications (user_id, application_id, title, message)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            adm["id"],
                            application_id,
                            f"Admin Verification Needed: {app['application_uid']}",
                            f"{app['doc_name']} for {app['student_name']} ({app['usn']}) received Principal first approval. Verify records and forward to Principal.",
                        ),
                    )

            return_msg = f"Principal decision '{decision}' recorded successfully."
        finally:
            cursor.close()

    from services.audit_service import record_audit_log
    from services.email_service import send_email_async
    action_map = {"approved": "PRINCIPAL_FIRST_APPROVED", "rejected": "PRINCIPAL_REJECTED", "returned": "PRINCIPAL_RETURNED"}
    record_audit_log(principal_user["id"], "principal", action_map[decision], application_id, hist_remark)

    if app.get("student_email"):
        send_email_async(
            app["student_email"],
            f"Application {app['application_uid']} - Update ({decision.title()})",
            f"Hello {app['student_name']},\n\nStatus: {decision.title()}.\nRemarks: {hist_remark}",
        )
    if decision == "approved":
        return True, "Principal first approval recorded and forwarded to Admin Office for verification."
    return True, return_msg


def admin_verify_decide(application_id, admin_user, decision, remarks="", returned_to_stage="hod_review"):
    if decision not in ("verified", "returned"):
        return False, "Invalid Admin verification decision."
    remarks = (remarks or "").strip()
    if decision == "returned" and not remarks:
        return False, "Mandatory reason is required when returning an application."
    if decision == "returned" and returned_to_stage not in ("submitted", "hod_review", "principal_approval"):
        returned_to_stage = "hod_review"

    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT da.*, s.user_id AS student_user_id, s.full_name AS student_name, s.usn,
                       s.email AS student_email, dt.name AS doc_name
                FROM document_applications da
                JOIN students s ON s.id = da.student_id
                JOIN document_types dt ON dt.id = da.document_type_id
                WHERE da.id = %s
                FOR UPDATE
                """,
                (application_id,),
            )
            app = cursor.fetchone()
            if not app:
                return False, "Application not found."
            if app["status"] != "principal_approved":
                return False, "Only applications with Principal first approval can be verified by Admin Office."

            if decision == "verified":
                new_status = "admin_verified"
                new_stage = "principal_final_verification"
                ret_stage = None
                hist_remark = remarks or "Student records and document details verified by Admin Office."
            else:
                new_status = "returned_for_clarification"
                new_stage = returned_to_stage
                ret_stage = returned_to_stage
                hist_remark = remarks

            cursor.execute(
                """
                UPDATE document_applications
                SET status = %s, current_stage = %s, returned_to_stage = %s
                WHERE id = %s
                """,
                (new_status, new_stage, ret_stage, application_id),
            )
            cursor.execute(
                """
                INSERT INTO admin_verifications (application_id, admin_user_id, decision, remarks, returned_to_stage)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (application_id, admin_user["id"], decision, hist_remark, ret_stage),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, previous_status, new_status, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'admin_processing', %s, %s, %s, %s, 'admin', %s)
                """,
                (application_id, app["status"], new_status, new_status, admin_user["id"], hist_remark),
            )

            if decision == "verified":
                cursor.execute("SELECT id FROM users WHERE role = 'principal' AND is_active = 1")
                for pri in cursor.fetchall():
                    cursor.execute(
                        """
                        INSERT INTO notifications (user_id, application_id, title, message)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            pri["id"],
                            application_id,
                            f"Pending Final Digital Verification: {app['application_uid']}",
                            f"Admin Office verified {app['doc_name']} for {app['student_name']} ({app['usn']}). Ready for Principal final digital verification.",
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
                            f"Admin Verified: {app['application_uid']}",
                            "Admin Office verified your records and forwarded the document to the Principal for final digital verification.",
                        ),
                    )
            else:
                if app["student_user_id"]:
                    cursor.execute(
                        """
                        INSERT INTO notifications (user_id, application_id, title, message)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            app["student_user_id"],
                            application_id,
                            f"Returned by Admin Office: {app['application_uid']}",
                            f"Admin Office returned your {app['doc_name']} application: {hist_remark}",
                        ),
                    )
        finally:
            cursor.close()

    from services.audit_service import record_audit_log
    from services.email_service import send_email_async
    action_type = "ADMIN_VERIFIED" if decision == "verified" else "ADMIN_RETURNED"
    record_audit_log(admin_user["id"], "admin", action_type, application_id, hist_remark)

    if app.get("student_email"):
        send_email_async(
            app["student_email"],
            f"Application {app['application_uid']} - Admin Verification Update",
            f"Hello {app['student_name']},\n\nAdmin Office update: {decision.title()}.\nRemarks: {hist_remark}",
        )
    if decision == "verified":
        return True, "Admin verification completed and forwarded to Principal for final digital verification."
    return True, "Application returned to previous stage with remarks."


def principal_final_verify_decide(application_id, principal_user, decision, remarks="", returned_to_stage="admin_processing"):
    if decision not in ("verified", "rejected", "returned"):
        return False, "Invalid Principal final verification decision."
    remarks = (remarks or "").strip()
    if decision in ("rejected", "returned") and not remarks:
        return False, "Remarks are required when rejecting or returning for corrections."
    if decision == "returned" and returned_to_stage not in ("admin_processing", "hod_review", "submitted"):
        returned_to_stage = "admin_processing"

    import hashlib
    import hmac
    from datetime import datetime
    from config import Config

    if decision == "verified":
        ts_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S IST")
        sig_payload = f"{application_id}|{principal_user['id']}|{ts_str}|{Config.HASH_SALT}".encode("utf-8")
        signature_ref = "SIG-" + hmac.new(Config.HASH_SALT.encode("utf-8"), sig_payload, hashlib.sha256).hexdigest()[:16].upper()
        signature_method = "HMAC-SHA256-ELECTRONIC-APPROVAL"

        from services.certificate_service import generate_certificate
        ok_gen, gen_msg = generate_certificate(
            application_id,
            principal_user["id"],
            remarks=remarks or "Digitally verified and authorized by Principal.",
            signature_ref=signature_ref,
            signature_method=signature_method,
        )
        if not ok_gen:
            return False, gen_msg
        return True, f"Principal final digital verification completed. {gen_msg}"

    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT da.*, s.user_id AS student_user_id, s.full_name AS student_name, s.usn,
                       s.email AS student_email, dt.name AS doc_name
                FROM document_applications da
                JOIN students s ON s.id = da.student_id
                JOIN document_types dt ON dt.id = da.document_type_id
                WHERE da.id = %s
                FOR UPDATE
                """,
                (application_id,),
            )
            app = cursor.fetchone()
            if not app:
                return False, "Application not found."
            if app["status"] != "admin_verified":
                return False, "Only Admin-verified applications are eligible for Principal final digital verification."

            new_status = "principal_rejected" if decision == "rejected" else "returned_for_clarification"
            new_stage = "rejected" if decision == "rejected" else returned_to_stage
            ret_stage = None if decision == "rejected" else returned_to_stage

            cursor.execute(
                """
                UPDATE document_applications
                SET status = %s, current_stage = %s, returned_to_stage = %s
                WHERE id = %s
                """,
                (new_status, new_stage, ret_stage, application_id),
            )
            cursor.execute(
                """
                INSERT INTO principal_final_verifications (application_id, principal_user_id, decision, remarks)
                VALUES (%s, %s, %s, %s)
                """,
                (application_id, principal_user["id"], decision, remarks),
            )
            cursor.execute(
                """
                INSERT INTO application_status_history
                    (application_id, stage, previous_status, new_status, status, action_by_user_id, action_by_role, remarks)
                VALUES (%s, 'principal_final_verification', %s, %s, %s, %s, 'principal', %s)
                """,
                (application_id, app["status"], new_status, new_status, principal_user["id"], remarks),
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
                        f"Final Verification Update: {app['application_uid']}",
                        f"Principal {decision} your {app['doc_name']} application: {remarks}",
                    ),
                )
        finally:
            cursor.close()

    from services.audit_service import record_audit_log
    action_type = "PRINCIPAL_FINAL_REJECTED" if decision == "rejected" else "PRINCIPAL_FINAL_RETURNED"
    record_audit_log(principal_user["id"], "principal", action_type, application_id, remarks)
    return True, f"Application {decision} during final digital verification."
