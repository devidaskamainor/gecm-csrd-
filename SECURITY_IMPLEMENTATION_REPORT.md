# Security Implementation Report — GECM Portal

All Priority 1–12 security hardening controls have been implemented into the existing GECM Centralized Students Records & Document Issuance System without breaking existing workflows, UI layouts, or database records.

## Summary of Implemented Controls

1. **Authentication & Password Security (`services/security.py`, `routes/auth_routes.py`)**
   - Upgraded password hashing to **Argon2id** (`argon2-cffi`) with transparent legacy Werkzeug hash verification and automatic rehash-on-login (`needs_password_rehash`).
   - Eliminated login enumeration differences by returning uniform failure messages (`"Invalid credentials for this portal."`).
   - Added **progressive temporary account lockout** (`ACCOUNT_LOCKOUT_THRESHOLD=5`, `ACCOUNT_LOCKOUT_MINUTES=15`) using `failed_login_attempts` and `locked_until`.
   - Added **password reauthentication** for changing passwords (`/account/change-password`), enabling/disabling 2FA, and account deactivation (`/account/delete`).
   - Invalidated active sessions on password reset, password change, 2FA change, and account deactivation by incrementing `users.session_version`.

2. **Two-Factor Authentication (TOTP 2FA) (`services/security.py`, `routes/auth_routes.py`, `templates/auth/verify_2fa.html`, `templates/auth/account_settings.html`)**
   - Implemented RFC 6238 6-digit TOTP authentication with QR-code enrollment (`otpauth://totp/...`), Fernet-encrypted TOTP secrets (`totp_secret_enc`), and single-use SHA-256 hashed backup recovery codes (`totp_recovery_hashes`).

3. **Session Management & HTTPS/TLS (`config.py`, `app.py`)**
   - Enforced session regeneration (`session.clear()`) on login and 2FA completion.
   - Added backend **idle timeout** enforcement (`IDLE_TIMEOUT_MINUTES=15`) and `session_version` verification in `@app.before_request`.
   - Added `SESSION_COOKIE_SECURE` and `FORCE_HTTPS` production toggles plus `Strict-Transport-Security` when HTTPS is enabled.

4. **Centralized RBAC & Workflow Integrity (`services/security.py`, `routes/*.py`)**
   - Added `RBAC_PERMISSIONS`, `has_permission()`, and `@permission_required()` (deny by default).
   - Preserved strict 4-stage workflow isolation (`Student -> HOD -> Principal -> Admin -> Issued`) and audit logging (`audit_logs`).

5. **XSS, CSRF, Headers & Error Handling (`app.py`, `static/js/portal.js`, `templates/public/verify.html`)**
   - Added `escapeHtml()` sanitization before all `innerHTML` insertions in `portal.js` and `verify.html`.
   - Added `@app.after_request` security headers (`Content-Security-Policy` with `frame-ancestors 'self'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, and conditional HSTS).
   - Added custom error handlers for `400`, `401`, `403`, `404`, `405`, `413`, `429`, `mysql.connector.Error`, and `500` without leaking stack traces, SQL, or paths.

6. **File Upload & Path Traversal Protection (`services/security.py`, `app.py`, `routes/*.py`)**
   - Added magic-byte signature validation (`%PDF-`, PNG, JPEG) and double-extension / null-byte rejection in `save_uploaded_file`.
   - Enforced `safe_resolve_path()` canonical `os.path.realpath` containment across all download/preview/photo routes.

7. **Database Migrations, Indexes & Encrypted Backups (`database/migrate.py`, `services/backup_service.py`, `routes/admin_routes.py`, `templates/admin/backups.html`)**
   - Added `schema_migrations` version tracking (`001_initial_hardening`, `002_auth_lockout_2fa`, `003_security_indexes`) and 6 targeted indexes.
   - Upgraded backups to Fernet-encrypted `.sql.enc` with `.sha256` sidecars and Admin **Verify Integrity** (`POST /admin/backups/verify/<filename>`).

8. **Dependency Audit (`pip-audit`)**
   - Ran `pip-audit` against `.venv`: `No known vulnerabilities found`.
