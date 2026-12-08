# Security Audit Report — GECM Centralized Students Records & Document Issuance System

**Audit Date:** 2026-12-07  
**Institution:** Government Engineering College, Mosalehosahalli (GECM)  
**Technology Stack:** Python 3.15, Flask 3.1.3, Jinja2, Bootstrap 5.3.3, MySQL 8.0 (`mysql-connector-python`), ReportLab, LaTeX (`pdflatex`), `google-genai` SDK.

---

## Executive Summary

A full-stack security audit was conducted across authentication, RBAC/authorization, session management, input validation, SQL injection, XSS, CSRF, file upload/download handling, database indexing/migrations/backups, HTTP security headers, certificate/QR verification, AI assistant integration, and Python dependencies (`pip-audit`).

---

## Findings Summary

| ID | Vulnerability / Gap | Severity | Affected Module(s) | Status |
|---|---|---|---|---|
| AUD-01 | Missing HTTP Security Headers (CSP, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, HSTS) | High | `app.py` | Planned -> Implementing |
| AUD-02 | DOM-based XSS risk via unescaped `innerHTML` interpolation | High | `templates/public/verify.html`, `static/js/portal.js` | Planned -> Implementing |
| AUD-03 | File upload validates filename extension only (no magic-byte / MIME signature check) | High | `services/security.py` | Planned -> Implementing |
| AUD-04 | File download routes lack centralized canonical path-containment (`os.path.realpath`) verification | High | `app.py`, `routes/hod_routes.py`, `routes/principal_routes.py`, `routes/student_routes.py`, `routes/admin_routes.py`, `routes/public_routes.py` | Planned -> Implementing |
| AUD-05 | Missing backend idle session timeout enforcement & `session_version` invalidation on password reset/2FA change | High | `app.py`, `routes/auth_routes.py` | Planned -> Implementing |
| AUD-06 | No Two-Factor Authentication (TOTP) or backup recovery codes | High | `routes/auth_routes.py`, `database/migrate.py` | Planned -> Implementing |
| AUD-07 | Plaintext `.sql` database backups without encryption or SHA-256 integrity verification | High | `services/backup_service.py`, `routes/admin_routes.py` | Planned -> Implementing |
| AUD-08 | Login lacks per-account progressive lockout (`failed_login_attempts`, `locked_until`) and leaks deactivated-vs-wrong-password distinction | Medium | `routes/auth_routes.py` | Planned -> Implementing |
| AUD-09 | Password hashing uses Werkzeug default instead of Argon2id (`argon2-cffi`) | Medium | `routes/auth_routes.py`, `services/security.py` | Planned -> Implementing |
| AUD-10 | Sensitive operations (account deletion, password change, 2FA changes) lack explicit password reauthentication | Medium | `routes/auth_routes.py` | Planned -> Implementing |
| AUD-11 | Missing error handlers for HTTP `400`, `401`, `405`, `429` | Medium | `app.py` | Planned -> Implementing |
| AUD-12 | Missing `SESSION_COOKIE_SECURE` flag configuration & HTTPS enforcement toggle for production | Medium | `config.py`, `app.py` | Planned -> Implementing |
| AUD-13 | Missing versioned migration tracking (`schema_migrations`) and composite/hash indexes for SLA & tamper checks | Medium | `database/migrate.py`, `database/schema.sql` | Planned -> Implementing |
| AUD-14 | `RBAC` permission matrix not centralized in a single permission-policy helper | Low | `services/security.py` | Planned -> Implementing |
| AUD-15 | Dependency Vulnerability Scan (`pip-audit`) | Info | `.venv` / `requirements.txt` | Verified (`No known vulnerabilities found`) |

---

## Detailed Findings

### AUD-01: Missing HTTP Security Headers (High)
- **Affected:** `app.py`
- **Explanation:** Responses do not include `Content-Security-Policy` (including `frame-ancestors 'self'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, or `Strict-Transport-Security` (when HTTPS is enabled).
- **Impact:** Increases exposure to MIME-sniffing, clickjacking, and script injection.
- **Recommended Solution:** Add `@app.after_request` in `app.py` to attach compatible security headers on all responses.

### AUD-02: DOM-based XSS via Unescaped `innerHTML` (High)
- **Affected:** `templates/public/verify.html`, `static/js/portal.js`
- **Explanation:** JSON fields returned by `/track` and `/api/verify-pdf` (`student_name`, `rejection_remarks`, `message`, `error`) are interpolated directly into `innerHTML` template literals.
- **Impact:** If any stored field or error payload contains HTML/JS metacharacters, it could execute in the victim's browser.
- **Recommended Solution:** Add a shared `escapeHtml()` helper in `portal.js` and `verify.html` and escape all dynamic fields before `innerHTML` insertion.

### AUD-03: Missing Magic-Byte / File Signature Validation on Uploads (High)
- **Affected:** `services/security.py` (`save_uploaded_file`)
- **Explanation:** Upload validation checks filename extension (`allowed_file`) and `MAX_CONTENT_LENGTH` (5 MB), but does not inspect file header magic bytes (`%PDF-`, PNG `\x89PNG\r\n\x1a\n`, JPEG `\xff\xd8\xff`) or reject double-extension tricks like `doc.php.pdf` / null bytes.
- **Impact:** Malicious HTML/script/executable files renamed with `.pdf` or `.jpg` extensions could be uploaded.
- **Recommended Solution:** Validate magic bytes + sanitize filenames + reject null bytes and suspicious double extensions in `save_uploaded_file`.

### AUD-04: Missing Centralized Path Containment Verification on Downloads (High)
- **Affected:** `app.py`, `routes/hod_routes.py`, `routes/principal_routes.py`, `routes/student_routes.py`, `routes/admin_routes.py`, `routes/public_routes.py`
- **Explanation:** Download handlers construct paths via `os.path.join(base, rel_path)` without verifying via `os.path.realpath()` that the resolved path stays strictly inside `base`.
- **Impact:** If a relative path in DB or request were ever manipulated with `../`, arbitrary file read could occur.
- **Recommended Solution:** Implement `safe_resolve_path(base_dir, rel_path)` in `services/security.py` and use it across all file download/preview routes.

### AUD-05 & AUD-06 & AUD-08 & AUD-09 & AUD-10: Authentication, Session, Lockout, Argon2id & 2FA (High / Medium)
- **Affected:** `routes/auth_routes.py`, `app.py`, `services/security.py`, `database/migrate.py`
- **Explanation:**
  - Login distinguishes deactivated accounts from wrong passwords in flash messages (`AUD-08`).
  - No per-account `failed_login_attempts` / `locked_until` progressive lockout (`AUD-08`).
  - Passwords use Werkzeug default hash rather than Argon2id (`AUD-09`).
  - Backend does not enforce idle timeout or invalidate active sessions when password/2FA changes (`AUD-05`).
  - No TOTP 2FA with encrypted secrets and hashed recovery codes (`AUD-06`).
  - Account deletion / password change lack password reauthentication (`AUD-10`).
- **Recommended Solution:** Implement Argon2id hashing with transparent Werkzeug legacy verification + auto-upgrade on login, uniform login error messages, progressive temporary lockout (5 failed attempts -> 15 min lock), backend idle timeout + `session_version` check in `before_request`, reauthentication for sensitive actions, and RFC 6238 TOTP 2FA with QR enrollment and recovery codes.

### AUD-07: Plaintext Database Backups Without Encryption or Integrity Verification (High)
- **Affected:** `services/backup_service.py`, `routes/admin_routes.py`
- **Explanation:** Backups are written as unencrypted `.sql` files without SHA-256 integrity verification or encrypted storage.
- **Impact:** Anyone gaining read access to the backup directory can read all student PII and password hashes.
- **Recommended Solution:** Encrypt backups at rest using `cryptography.fernet.Fernet` (`.sql.enc`) with a SHA-256 sidecar/manifest (`.sha256`), verify integrity before download/restore, and add a secure Admin restore-verification/test endpoint.

### AUD-11 & AUD-12 & AUD-13 & AUD-14: Error Handlers, HTTPS Config, Migrations/Indexes, Central RBAC (Medium / Low)
- **Affected:** `app.py`, `config.py`, `database/migrate.py`, `services/security.py`
- **Recommended Solution:** Add `400`, `401`, `405`, `429` error handlers; add `SESSION_COOKIE_SECURE` and production HTTPS redirect/HSTS toggle; add `schema_migrations` version table + composite/hash indexes; centralize `RBAC_PERMISSIONS` + `permission_required()` in `services/security.py`.
