import os
import mysql.connector
from config import Config


def _get_columns(cursor, table_name):
    cursor.execute(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
        """,
        (Config.MYSQL_DATABASE, table_name),
    )
    return {row["COLUMN_NAME"] for row in cursor.fetchall()}


def _index_exists(cursor, table_name, index_name):
    cursor.execute(
        """
        SELECT 1
        FROM INFORMATION_SCHEMA.STATISTICS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND INDEX_NAME = %s
        LIMIT 1
        """,
        (Config.MYSQL_DATABASE, table_name, index_name),
    )
    return cursor.fetchone() is not None


def _ensure_index(cursor, table_name, index_name, columns_sql):
    if not _index_exists(cursor, table_name, index_name):
        cursor.execute(f"CREATE INDEX {index_name} ON {table_name} ({columns_sql})")


def _record_migration(cursor, version, description):
    cursor.execute(
        """
        INSERT IGNORE INTO schema_migrations (version, description)
        VALUES (%s, %s)
        """,
        (version, description),
    )


def run_migrations():
    conn = mysql.connector.connect(
        host=Config.MYSQL_HOST,
        port=Config.MYSQL_PORT,
        user=Config.MYSQL_USER,
        password=Config.MYSQL_PASSWORD,
        database=Config.MYSQL_DATABASE,
        charset="utf8mb4",
        collation="utf8mb4_unicode_ci",
    )
    cursor = conn.cursor(dictionary=True)
    try:
        user_cols = _get_columns(cursor, "users")
        alter_users = []
        if "email_verified" not in user_cols:
            alter_users.append("ADD COLUMN email_verified TINYINT(1) NOT NULL DEFAULT 0 AFTER is_active")
        if "email_verification_token" not in user_cols:
            alter_users.append("ADD COLUMN email_verification_token VARCHAR(128) NULL AFTER email_verified")
        if "email_verification_expires_at" not in user_cols:
            alter_users.append("ADD COLUMN email_verification_expires_at DATETIME NULL AFTER email_verification_token")
        if "onboarding_completed" not in user_cols:
            alter_users.append("ADD COLUMN onboarding_completed TINYINT(1) NOT NULL DEFAULT 0 AFTER email_verification_expires_at")
        if "deleted_at" not in user_cols:
            alter_users.append("ADD COLUMN deleted_at DATETIME NULL AFTER onboarding_completed")
        if "deletion_reason" not in user_cols:
            alter_users.append("ADD COLUMN deletion_reason VARCHAR(255) NULL AFTER deleted_at")
        if "last_login_ip" not in user_cols:
            alter_users.append("ADD COLUMN last_login_ip VARCHAR(64) NULL AFTER last_login_at")
        if "session_version" not in user_cols:
            alter_users.append("ADD COLUMN session_version INT NOT NULL DEFAULT 1 AFTER last_login_ip")
        if "failed_login_attempts" not in user_cols:
            alter_users.append("ADD COLUMN failed_login_attempts INT NOT NULL DEFAULT 0 AFTER session_version")
        if "locked_until" not in user_cols:
            alter_users.append("ADD COLUMN locked_until DATETIME NULL AFTER failed_login_attempts")
        if "totp_enabled" not in user_cols:
            alter_users.append("ADD COLUMN totp_enabled TINYINT(1) NOT NULL DEFAULT 0 AFTER locked_until")
        if "totp_secret_enc" not in user_cols:
            alter_users.append("ADD COLUMN totp_secret_enc TEXT NULL AFTER totp_enabled")
        if "totp_recovery_hashes" not in user_cols:
            alter_users.append("ADD COLUMN totp_recovery_hashes TEXT NULL AFTER totp_secret_enc")
        if alter_users:
            cursor.execute(f"ALTER TABLE users {', '.join(alter_users)}")
            cursor.execute("UPDATE users SET email_verified = 1 WHERE is_active = 1 AND deleted_at IS NULL")

        issued_cols = _get_columns(cursor, "issued_documents")
        alter_issued = []
        if "sha256_hash" not in issued_cols:
            alter_issued.append("ADD COLUMN sha256_hash VARCHAR(64) NULL AFTER qr_code_path")
        if "pdf_file_hash" not in issued_cols:
            alter_issued.append("ADD COLUMN pdf_file_hash VARCHAR(64) NULL AFTER sha256_hash")
        if "is_revoked" not in issued_cols:
            alter_issued.append("ADD COLUMN is_revoked TINYINT(1) NOT NULL DEFAULT 0 AFTER pdf_file_hash")
        if alter_issued:
            cursor.execute(f"ALTER TABLE issued_documents {', '.join(alter_issued)}")

        verif_cols = _get_columns(cursor, "certificate_verifications")
        alter_verif = []
        if "sha256_hash" not in verif_cols:
            alter_verif.append("ADD COLUMN sha256_hash VARCHAR(64) NULL AFTER issue_date")
        if "pdf_file_hash" not in verif_cols:
            alter_verif.append("ADD COLUMN pdf_file_hash VARCHAR(64) NULL AFTER sha256_hash")
        if "principal_approved_at" not in verif_cols:
            alter_verif.append("ADD COLUMN principal_approved_at DATETIME NULL AFTER pdf_file_hash")
        if "issue_date_str" not in verif_cols:
            alter_verif.append("ADD COLUMN issue_date_str VARCHAR(32) NULL AFTER issue_date")
        if "hod_name" not in verif_cols:
            alter_verif.append("ADD COLUMN hod_name VARCHAR(150) NULL AFTER issue_date_str")
        if "hod_date_str" not in verif_cols:
            alter_verif.append("ADD COLUMN hod_date_str VARCHAR(64) NULL AFTER hod_name")
        if "principal_name" not in verif_cols:
            alter_verif.append("ADD COLUMN principal_name VARCHAR(150) NULL AFTER hod_date_str")
        if "principal_date_str" not in verif_cols:
            alter_verif.append("ADD COLUMN principal_date_str VARCHAR(64) NULL AFTER principal_name")
        if "is_revoked" not in verif_cols:
            alter_verif.append("ADD COLUMN is_revoked TINYINT(1) NOT NULL DEFAULT 0 AFTER is_valid")
        if "revoked_at" not in verif_cols:
            alter_verif.append("ADD COLUMN revoked_at DATETIME NULL AFTER is_revoked")
        if "revocation_reason" not in verif_cols:
            alter_verif.append("ADD COLUMN revocation_reason VARCHAR(255) NULL AFTER revoked_at")
        if "revoked_by_user_id" not in verif_cols:
            alter_verif.append("ADD COLUMN revoked_by_user_id INT NULL AFTER revocation_reason")
        if alter_verif:
            cursor.execute(f"ALTER TABLE certificate_verifications {', '.join(alter_verif)}")

        student_cols = _get_columns(cursor, "students")
        alter_students = []
        if "title" not in student_cols:
            alter_students.append("ADD COLUMN title VARCHAR(32) NULL AFTER full_name")
        if "parent_name" not in student_cols:
            alter_students.append("ADD COLUMN parent_name VARCHAR(150) NULL AFTER full_name")
        if "parent_rel" not in student_cols:
            alter_students.append("ADD COLUMN parent_rel VARCHAR(16) NULL DEFAULT 'S/o' AFTER parent_name")
        if "mobile_verified" not in student_cols:
            alter_students.append("ADD COLUMN mobile_verified TINYINT(1) NOT NULL DEFAULT 0 AFTER mobile")
        if "terms_accepted_at" not in student_cols:
            alter_students.append("ADD COLUMN terms_accepted_at DATETIME NULL AFTER address")
        if "policy_version" not in student_cols:
            alter_students.append("ADD COLUMN policy_version VARCHAR(32) NULL AFTER terms_accepted_at")
        if alter_students:
            cursor.execute(f"ALTER TABLE students {', '.join(alter_students)}")

        app_cols = _get_columns(cursor, "document_applications")
        if "generation_error" not in app_cols:
            cursor.execute("ALTER TABLE document_applications ADD COLUMN generation_error TEXT NULL AFTER returned_to_stage")

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INT AUTO_INCREMENT PRIMARY KEY,
                actor_id INT NULL,
                actor_role VARCHAR(32) NOT NULL,
                action_type VARCHAR(64) NOT NULL,
                target_application_id INT NULL,
                ip_address VARCHAR(64) NULL,
                details TEXT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_audit_role (actor_role),
                INDEX idx_audit_action (action_type),
                INDEX idx_audit_created (created_at)
            ) ENGINE=InnoDB
            """
        )

        # Backfill pdf_file_hash for any existing issued documents
        cursor.execute(
            """
            SELECT idocs.id, idocs.file_path
            FROM issued_documents idocs
            WHERE idocs.pdf_file_hash IS NULL
            """
        )
        import hashlib
        for row in cursor.fetchall():
            abs_p = os.path.join(Config.GENERATED_DOCUMENTS_FOLDER, row["file_path"])
            if os.path.exists(abs_p):
                with open(abs_p, "rb") as pf:
                    fhash = hashlib.sha256(pf.read()).hexdigest()
                cursor.execute("UPDATE issued_documents SET pdf_file_hash = %s WHERE id = %s", (fhash, row["id"]))
                cursor.execute(
                    "UPDATE certificate_verifications SET pdf_file_hash = %s WHERE issued_document_id = %s",
                    (fhash, row["id"]),
                )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version VARCHAR(64) PRIMARY KEY,
                description VARCHAR(255) NOT NULL,
                applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB
            """
        )

        # Targeted composite & verification hash indexes (non-duplicate)
        _ensure_index(cursor, "document_applications", "idx_app_doctype_status", "document_type_id, status")
        _ensure_index(cursor, "document_applications", "idx_app_status_submitted", "status, submitted_at")
        _ensure_index(cursor, "hod_approvals", "idx_hod_user_decision", "hod_user_id, decision")
        _ensure_index(cursor, "principal_approvals", "idx_principal_user_decision", "principal_user_id, decision")
        _ensure_index(cursor, "certificate_verifications", "idx_verif_sha256", "sha256_hash")
        _ensure_index(cursor, "certificate_verifications", "idx_verif_pdf_hash", "pdf_file_hash")

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS registration_otps (
                id INT AUTO_INCREMENT PRIMARY KEY,
                channel ENUM('email', 'mobile') NOT NULL,
                target VARCHAR(150) NOT NULL,
                otp_hash VARCHAR(64) NOT NULL,
                expires_at DATETIME NOT NULL,
                attempts TINYINT UNSIGNED NOT NULL DEFAULT 0,
                verified_at DATETIME NULL,
                consumed_at DATETIME NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_reg_otp_target (channel, target, created_at)
            ) ENGINE=InnoDB
            """
        )

        cursor.execute(
            """
            ALTER TABLE document_applications
            MODIFY COLUMN status ENUM(
                'submitted',
                'hod_approved',
                'hod_rejected',
                'returned_for_clarification',
                'principal_approved',
                'principal_rejected',
                'admin_verified',
                'principal_digitally_verified',
                'issued'
            ) NOT NULL DEFAULT 'submitted',
            MODIFY COLUMN current_stage ENUM(
                'submitted',
                'hod_review',
                'principal_approval',
                'admin_processing',
                'principal_final_verification',
                'document_issued',
                'rejected'
            ) NOT NULL DEFAULT 'hod_review'
            """
        )

        hist_cols = _get_columns(cursor, "application_status_history")
        alter_hist = []
        if "previous_status" not in hist_cols:
            alter_hist.append("ADD COLUMN previous_status VARCHAR(40) NULL AFTER stage")
        if "new_status" not in hist_cols:
            alter_hist.append("ADD COLUMN new_status VARCHAR(40) NULL AFTER previous_status")
        if alter_hist:
            cursor.execute(f"ALTER TABLE application_status_history {', '.join(alter_hist)}")

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS admin_verifications (
                id INT AUTO_INCREMENT PRIMARY KEY,
                application_id INT NOT NULL,
                admin_user_id INT NOT NULL,
                decision ENUM('verified', 'returned') NOT NULL,
                remarks TEXT NULL,
                returned_to_stage VARCHAR(32) NULL,
                decided_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT fk_admin_verif_app FOREIGN KEY (application_id)
                    REFERENCES document_applications(id) ON DELETE CASCADE ON UPDATE CASCADE,
                CONSTRAINT fk_admin_verif_user FOREIGN KEY (admin_user_id)
                    REFERENCES users(id) ON DELETE RESTRICT ON UPDATE CASCADE,
                INDEX idx_admin_verif_app (application_id)
            ) ENGINE=InnoDB
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS principal_final_verifications (
                id INT AUTO_INCREMENT PRIMARY KEY,
                application_id INT NOT NULL,
                principal_user_id INT NOT NULL,
                decision ENUM('verified', 'rejected', 'returned') NOT NULL,
                remarks TEXT NULL,
                signature_ref VARCHAR(128) NULL,
                signature_method VARCHAR(64) NULL,
                verified_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT fk_pfv_app FOREIGN KEY (application_id)
                    REFERENCES document_applications(id) ON DELETE CASCADE ON UPDATE CASCADE,
                CONSTRAINT fk_pfv_user FOREIGN KEY (principal_user_id)
                    REFERENCES users(id) ON DELETE RESTRICT ON UPDATE CASCADE,
                INDEX idx_pfv_app (application_id)
            ) ENGINE=InnoDB
            """
        )

        issued_cols2 = _get_columns(cursor, "issued_documents")
        alter_issued2 = []
        if "digital_signature_ref" not in issued_cols2:
            alter_issued2.append("ADD COLUMN digital_signature_ref VARCHAR(128) NULL AFTER is_revoked")
        if "digital_signature_method" not in issued_cols2:
            alter_issued2.append("ADD COLUMN digital_signature_method VARCHAR(64) NULL AFTER digital_signature_ref")
        if "principal_verified_at" not in issued_cols2:
            alter_issued2.append("ADD COLUMN principal_verified_at DATETIME NULL AFTER digital_signature_method")
        if alter_issued2:
            cursor.execute(f"ALTER TABLE issued_documents {', '.join(alter_issued2)}")

        _record_migration(cursor, "001_initial_hardening", "Add audit_logs, verification hashes, and parent columns")
        _record_migration(cursor, "002_auth_lockout_2fa", "Add session_version, progressive lockout, and TOTP 2FA columns")
        _record_migration(cursor, "003_security_indexes", "Add SLA, review, and SHA-256 verification indexes")
        _record_migration(cursor, "004_strict_registration_otp", "Add student title, consent, mobile_verified, and registration_otps")
        _record_migration(cursor, "005_six_stage_principal_digital_verification", "Add 6-stage approval statuses, admin/principal final verification tables, and signature metadata")

        conn.commit()
    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    run_migrations()
    print("Database migration completed.")
