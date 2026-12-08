# Security Verification Report — GECM Portal

**Verification Date:** 2026-12-07  
**Automated Test Suite:** `.\.venv\Scripts\python.exe -m pytest -v` → **36 passed, 0 failed** (23.75s)  
**Dependency Vulnerability Scan:** `.\.venv\Scripts\python.exe -m pip_audit` → **No known vulnerabilities found**

---

## Issue Discovered & Fixed During Verification

- **Concurrent Approval Race Condition (`services/approval_service.py`):**
  - *Initial Test Result (`test_sec08_workflow_invalid_transitions_and_concurrency`):* **FAIL** — Two concurrent `hod_decide` calls on the same `submitted` application both succeeded (`2 == 1` assertion failed).
  - *Root Cause:* `hod_decide()` and `principal_decide()` read `document_applications` without `FOR UPDATE` row-level locking.
  - *Fix Applied:* Added `FOR UPDATE` row locking to both `SELECT ... FROM document_applications ... WHERE da.id = %s FOR UPDATE` queries in `services/approval_service.py`.
  - *Retest Result:* **PASS** — Exactly 1 concurrent approval succeeds and the second is cleanly rejected (`Application is not pending HOD review.`).

---

## Detailed Verification Matrix

| Test ID | Security Feature | Test Description | Expected Result | Actual Result | Status | Evidence | File / API | Corrective Action |
|---|---|---|---|---|---|---|---|---|
| VER-01 | Authentication & Password Hashing | Valid login, invalid login, wrong password, Argon2id hash & verification | Valid login succeeds; invalid/wrong password returns generic error | Verified | **PASS** | `test_argon2id_hashing_and_rbac_matrix`, `test_invalid_login_and_rbac` | `routes/auth_routes.py`, `services/security.py` | None |
| VER-02 | Session Invalidation (Logout & Password Change) | Logout clears session; changing password bumps `session_version` and invalidates other active sessions | Other session redirected (302) on next request; logged-out session redirected (302) | Verified | **PASS** | `test_sec01_auth_session_invalidation_after_logout_and_pw_change` | `app.py`, `routes/auth_routes.py` | None |
| VER-03 | Session Idle Timeout | Expired `last_activity_ts` triggers backend session clear | Protected route redirects (302) with expiry flash | Verified | **PASS** | `test_totp_2fa_setup_login_recovery_and_idle_timeout` | `app.py` | None |
| VER-04 | Password Reset & Email Verification | Token generation, email verification, single-use token reuse rejection | Reused reset/verification token rejected | Verified | **PASS** | `test_email_verification_and_token_reuse`, `test_password_reset_flow` | `routes/auth_routes.py` | None |
| VER-05 | Authorization & RBAC (4 Roles) | Unauthenticated access, Student A vs Student B, HOD cross-dept, Student/HOD/Principal calling Admin APIs | Unauthorized UI & API requests return 302 or 403 | Verified | **PASS** | `test_sec02_authorization_rbac_and_cross_role_apis`, `test_assistant.py` | `services/security.py`, `routes/*.py` | None |
| VER-06 | Input Validation & Oversized Requests | Invalid USN, email, mobile, empty/long AI messages, >5 MB upload | Validation errors shown; >5 MB upload returns HTTP 413 | Verified | **PASS** | `test_sec03_input_validation_sqli_xss_csrf_oversized`, `test_validation_history_clear_and_feedback` | `services/validators.py`, `app.py` | None |
| VER-07 | SQL Injection Protection | SQLi payloads in `/login/student` and `/track` | Rejected safely without SQL error or stack trace | Verified | **PASS** | `test_sec03_input_validation_sqli_xss_csrf_oversized` | `database/db_connection.py`, `routes/*.py` | None |
| VER-08 | CSRF & Security Headers | POST without `csrf_token`; inspect CSP, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy` | Missing CSRF returns 403; headers present on responses | Verified | **PASS** | `test_sec03_input_validation_sqli_xss_csrf_oversized`, `test_security_headers_and_error_handlers` | `app.py`, `services/security.py` | None |
| VER-09 | Brute-Force Lockout & Rate Limiting | 5 failed logins trigger temporary lockout; >10 login attempts / >25 AI requests trigger 429 | Account temporarily locked; rate limiter returns 429 | Verified | **PASS** | `test_progressive_lockout_and_session_invalidation`, `test_rate_limiting_and_error_logging`, `test_assistant_rate_limiting` | `routes/auth_routes.py`, `services/rate_limiter.py` | None |
| VER-10 | File Security & Path Traversal | Fake `.pdf` (HTML bytes), `doc.php.pdf` double extension, `../../.env` traversal | Rejected by magic-byte check & `safe_resolve_path` | Verified | **PASS** | `test_file_upload_magic_bytes_and_path_traversal`, `test_invalid_file_upload_rejected` | `services/security.py`, `routes/*.py` | None |
| VER-11 | Database Backup, Integrity & Restore | Encrypted `.sql.enc` creation, `.sha256` verification, full restore onto temporary DB `student_records_restore_test` | Restore creates all tables without touching production DB | Verified | **PASS** | `test_encrypted_backup_integrity_and_migrations`, `test_sec04_backup_restore_on_separate_test_database` | `services/backup_service.py`, `database/migrate.py` | None |
| VER-12 | Two-Factor Authentication (TOTP 2FA) | QR setup, encrypted secret, valid OTP, invalid OTP, expired OTP (-5 min), password-protected disable | Valid succeeds; invalid & expired rejected; secret encrypted in DB | Verified | **PASS** | `test_totp_2fa_setup_login_recovery_and_idle_timeout`, `test_sec07_totp_expired_invalid_and_reuse_check` | `routes/auth_routes.py`, `services/security.py` | None |
| VER-13 | Same-Window TOTP Replay | Reusing the same 6-digit TOTP within the same 30s window | Single-use TOTP tracking per user | Not enforced for same 30s step (low risk; rate-limited to 10/5m) | **NOT TESTED** | — | `services/security.py` | Optional future enhancement: store `last_totp_step` on `users` |
| VER-14 | Document Workflow & Concurrency | End-to-end Student -> HOD -> Principal -> Admin -> Issued, invalid stage skip, concurrent HOD approvals | Stage skip rejected; only 1 concurrent HOD approval succeeds | Verified after `FOR UPDATE` fix | **PASS** | `test_full_end_to_end_approval_and_qr_verification`, `test_sec08_workflow_invalid_transitions_and_concurrency` | `services/approval_service.py` | Fixed via `FOR UPDATE` |
| VER-15 | Certificate, QR & Tamper Security | Valid verification, invalid ID, modified PDF hash, revoked certificate, unauthorized download | Authentic/Tampered/Revoked detected; unauthorized downloads blocked | Verified | **PASS** | `test_four_document_types_pdf_download_rbac_and_tamper`, `test_pdf_tamper_verification_revocation_analytics_audit_and_bulk_csv` | `services/certificate_service.py`, `services/document_service.py` | None |
| VER-16 | Python Dependency Scan | `pip-audit` on `.venv` | 0 known vulnerabilities | `No known vulnerabilities found` | **PASS** | `pip-audit` CLI output | `requirements.txt` | None |
| VER-17 | Production HTTPS / TLS Enforcement | Live TLS certificate & HSTS over HTTPS | Tested at deployment layer | Local dev server uses HTTP (`FORCE_HTTPS=false`) | **BLOCKED** (Local dev HTTP) | `app.py` (`FORCE_HTTPS` toggle ready) | `config.py`, `DEPLOYMENT_SECURITY_CHECKLIST.md` | Enable `FORCE_HTTPS=true` & `SESSION_COOKIE_SECURE=true` behind Nginx/TLS in production |
