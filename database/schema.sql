-- Centralized Students Records and Document Issuance System
-- Normalized MySQL 8.0 Schema

CREATE DATABASE IF NOT EXISTS student_records_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE student_records_db;

-- 1. Departments
CREATE TABLE IF NOT EXISTS departments (
    id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(16) NOT NULL UNIQUE,
    name VARCHAR(120) NOT NULL UNIQUE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- 2. Users (All four roles: student, hod, principal, admin)
CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(64) NOT NULL UNIQUE,
    email VARCHAR(150) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('student', 'hod', 'principal', 'admin') NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    department_id INT NULL,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    email_verified TINYINT(1) NOT NULL DEFAULT 0,
    email_verification_token VARCHAR(128) NULL,
    email_verification_expires_at DATETIME NULL,
    onboarding_completed TINYINT(1) NOT NULL DEFAULT 0,
    deleted_at DATETIME NULL,
    deletion_reason VARCHAR(255) NULL,
    reset_token VARCHAR(128) NULL,
    reset_token_expires_at DATETIME NULL,
    last_login_at DATETIME NULL,
    last_login_ip VARCHAR(64) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_users_department FOREIGN KEY (department_id)
        REFERENCES departments(id) ON DELETE SET NULL ON UPDATE CASCADE,
    INDEX idx_users_role (role),
    INDEX idx_users_dept (department_id)
) ENGINE=InnoDB;

-- 3. Students
CREATE TABLE IF NOT EXISTS students (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NULL UNIQUE,
    usn VARCHAR(32) NOT NULL UNIQUE,
    full_name VARCHAR(150) NOT NULL,
    parent_name VARCHAR(150) NULL,
    parent_rel VARCHAR(16) NULL DEFAULT 'S/o',
    dob DATE NULL,
    gender ENUM('Male', 'Female', 'Other') NULL,
    email VARCHAR(150) NOT NULL,
    mobile VARCHAR(20) NOT NULL,
    department_id INT NOT NULL,
    semester TINYINT UNSIGNED NOT NULL DEFAULT 1,
    academic_year VARCHAR(16) NOT NULL,
    college_name VARCHAR(200) NOT NULL,
    admission_year SMALLINT UNSIGNED NOT NULL,
    address TEXT NULL,
    photo_path VARCHAR(255) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_students_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_students_department FOREIGN KEY (department_id)
        REFERENCES departments(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    INDEX idx_students_dept_sem (department_id, semester),
    INDEX idx_students_name (full_name)
) ENGINE=InnoDB;

-- 4. Academic Records
CREATE TABLE IF NOT EXISTS academic_records (
    id INT AUTO_INCREMENT PRIMARY KEY,
    student_id INT NOT NULL,
    semester TINYINT UNSIGNED NOT NULL,
    academic_year VARCHAR(16) NOT NULL,
    sgpa DECIMAL(4,2) NOT NULL DEFAULT 0.00,
    cgpa DECIMAL(4,2) NOT NULL DEFAULT 0.00,
    credits_earned SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    result_status ENUM('Pass', 'Fail', 'Pursuing', 'Withheld') NOT NULL DEFAULT 'Pursuing',
    remarks VARCHAR(255) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_academic_student FOREIGN KEY (student_id)
        REFERENCES students(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT uq_student_semester UNIQUE (student_id, semester)
) ENGINE=InnoDB;

-- 5. Document Types
CREATE TABLE IF NOT EXISTS document_types (
    id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(32) NOT NULL UNIQUE,
    name VARCHAR(120) NOT NULL UNIQUE,
    description TEXT NOT NULL,
    processing_days TINYINT UNSIGNED NOT NULL DEFAULT 3,
    requires_supporting_doc TINYINT(1) NOT NULL DEFAULT 0,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- 6. Document Applications
CREATE TABLE IF NOT EXISTS document_applications (
    id INT AUTO_INCREMENT PRIMARY KEY,
    application_uid VARCHAR(40) NOT NULL UNIQUE,
    student_id INT NOT NULL,
    department_id INT NOT NULL,
    document_type_id INT NOT NULL,
    purpose VARCHAR(255) NOT NULL,
    additional_details JSON NULL,
    supporting_doc_path VARCHAR(255) NULL,
    status ENUM(
        'submitted',
        'hod_approved',
        'hod_rejected',
        'returned_for_clarification',
        'principal_approved',
        'principal_rejected',
        'issued'
    ) NOT NULL DEFAULT 'submitted',
    current_stage ENUM(
        'submitted',
        'hod_review',
        'principal_approval',
        'admin_processing',
        'document_issued',
        'rejected'
    ) NOT NULL DEFAULT 'hod_review',
    returned_to_stage VARCHAR(32) NULL,
    generation_error TEXT NULL,
    submitted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_app_student FOREIGN KEY (student_id)
        REFERENCES students(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_app_department FOREIGN KEY (department_id)
        REFERENCES departments(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_app_doctype FOREIGN KEY (document_type_id)
        REFERENCES document_types(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    INDEX idx_app_status (status),
    INDEX idx_app_dept_status (department_id, status),
    INDEX idx_app_student (student_id),
    INDEX idx_app_submitted_at (submitted_at)
) ENGINE=InnoDB;

-- 7. Application Status History (Full Audit Trail)
CREATE TABLE IF NOT EXISTS application_status_history (
    id INT AUTO_INCREMENT PRIMARY KEY,
    application_id INT NOT NULL,
    stage VARCHAR(40) NOT NULL,
    status VARCHAR(40) NOT NULL,
    action_by_user_id INT NOT NULL,
    action_by_role ENUM('student', 'hod', 'principal', 'admin') NOT NULL,
    remarks TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_history_app FOREIGN KEY (application_id)
        REFERENCES document_applications(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_history_user FOREIGN KEY (action_by_user_id)
        REFERENCES users(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    INDEX idx_history_app (application_id, created_at)
) ENGINE=InnoDB;

-- 8. HOD Approvals
CREATE TABLE IF NOT EXISTS hod_approvals (
    id INT AUTO_INCREMENT PRIMARY KEY,
    application_id INT NOT NULL,
    hod_user_id INT NOT NULL,
    decision ENUM('approved', 'rejected') NOT NULL,
    remarks TEXT NULL,
    decided_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_hod_app FOREIGN KEY (application_id)
        REFERENCES document_applications(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_hod_user FOREIGN KEY (hod_user_id)
        REFERENCES users(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    INDEX idx_hod_app (application_id)
) ENGINE=InnoDB;

-- 9. Principal Approvals
CREATE TABLE IF NOT EXISTS principal_approvals (
    id INT AUTO_INCREMENT PRIMARY KEY,
    application_id INT NOT NULL,
    principal_user_id INT NOT NULL,
    decision ENUM('approved', 'rejected', 'returned') NOT NULL,
    remarks TEXT NULL,
    returned_to_stage VARCHAR(32) NULL,
    decided_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_principal_app FOREIGN KEY (application_id)
        REFERENCES document_applications(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_principal_user FOREIGN KEY (principal_user_id)
        REFERENCES users(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    INDEX idx_principal_app (application_id)
) ENGINE=InnoDB;

-- 10. Issued Documents
CREATE TABLE IF NOT EXISTS issued_documents (
    id INT AUTO_INCREMENT PRIMARY KEY,
    application_id INT NOT NULL UNIQUE,
    student_id INT NOT NULL,
    document_type_id INT NOT NULL,
    issued_by_admin_id INT NOT NULL,
    certificate_number VARCHAR(64) NOT NULL UNIQUE,
    verification_id VARCHAR(64) NOT NULL UNIQUE,
    file_path VARCHAR(255) NOT NULL,
    qr_code_path VARCHAR(255) NOT NULL,
    sha256_hash VARCHAR(64) NULL,
    pdf_file_hash VARCHAR(64) NULL,
    is_revoked TINYINT(1) NOT NULL DEFAULT 0,
    is_auto_generated TINYINT(1) NOT NULL DEFAULT 1,
    issued_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_issued_app FOREIGN KEY (application_id)
        REFERENCES document_applications(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_issued_student FOREIGN KEY (student_id)
        REFERENCES students(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_issued_doctype FOREIGN KEY (document_type_id)
        REFERENCES document_types(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_issued_admin FOREIGN KEY (issued_by_admin_id)
        REFERENCES users(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    INDEX idx_issued_student (student_id)
) ENGINE=InnoDB;

-- 11. Notifications
CREATE TABLE IF NOT EXISTS notifications (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    application_id INT NULL,
    title VARCHAR(150) NOT NULL,
    message TEXT NOT NULL,
    is_read TINYINT(1) NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_notif_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_notif_app FOREIGN KEY (application_id)
        REFERENCES document_applications(id) ON DELETE CASCADE ON UPDATE CASCADE,
    INDEX idx_notif_user_read (user_id, is_read, created_at)
) ENGINE=InnoDB;

-- 12. Certificate Verifications
CREATE TABLE IF NOT EXISTS certificate_verifications (
    id INT AUTO_INCREMENT PRIMARY KEY,
    verification_id VARCHAR(64) NOT NULL UNIQUE,
    issued_document_id INT NOT NULL UNIQUE,
    certificate_number VARCHAR(64) NOT NULL,
    student_name VARCHAR(150) NOT NULL,
    masked_usn VARCHAR(32) NOT NULL,
    document_type_name VARCHAR(120) NOT NULL,
    college_name VARCHAR(200) NOT NULL,
    issue_date DATE NOT NULL,
    issue_date_str VARCHAR(32) NULL,
    hod_name VARCHAR(150) NULL,
    hod_date_str VARCHAR(64) NULL,
    principal_name VARCHAR(150) NULL,
    principal_date_str VARCHAR(64) NULL,
    sha256_hash VARCHAR(64) NULL,
    pdf_file_hash VARCHAR(64) NULL,
    principal_approved_at DATETIME NULL,
    is_valid TINYINT(1) NOT NULL DEFAULT 1,
    is_revoked TINYINT(1) NOT NULL DEFAULT 0,
    revoked_at DATETIME NULL,
    revocation_reason VARCHAR(255) NULL,
    revoked_by_user_id INT NULL,
    verified_count INT NOT NULL DEFAULT 0,
    last_verified_at DATETIME NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_verif_issued FOREIGN KEY (issued_document_id)
        REFERENCES issued_documents(id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;


-- 13. Immutable System Audit Logs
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
) ENGINE=InnoDB;
