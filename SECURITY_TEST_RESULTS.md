# Security Test Results — GECM Portal

**Test Execution Date:** 2026-12-07  
**Command:** `.\.venv\Scripts\python.exe -m pytest -v`  
**Result:** **30 passed, 0 failed** (16.74s)  
**Dependency Scan:** `.\.venv\Scripts\python.exe -m pip_audit` → **No known vulnerabilities found**

---

## Automated Test Suites Verified

1. **Security Hardening Suite (`tests/test_security_hardening.py` — 6 passed)**
   - `test_argon2id_hashing_and_rbac_matrix`: Verified Argon2id `$argon2id$` hashing, password verification, legacy rehash detection, and deny-by-default RBAC permission matrix across all 4 roles.
   - `test_security_headers_and_error_handlers`: Verified `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Content-Security-Policy` (`frame-ancestors 'self'`), `Permissions-Policy`, custom `404` (no traceback), and `405`/`403` handling.
   - `test_file_upload_magic_bytes_and_path_traversal`: Verified rejection of HTML payloads disguised as `.pdf`, rejection of double extensions (`doc.php.pdf`), acceptance of valid `%PDF-` magic bytes, and blocking of `../` / `..\..\` path traversal via `safe_resolve_path`.
   - `test_progressive_lockout_and_session_invalidation`: Verified temporary account lockout after `ACCOUNT_LOCKOUT_THRESHOLD` (5) failed attempts.
   - `test_totp_2fa_setup_login_recovery_and_idle_timeout`: Verified 2FA QR setup, encrypted `totp_secret_enc` storage, 2-step `/login/2fa` verification, password-reauthenticated 2FA disable, and backend idle session timeout expiration.
   - `test_encrypted_backup_integrity_and_migrations`: Verified Fernet-encrypted `.sql.enc` backup creation, `.sha256` integrity verification, and `schema_migrations` (`003_security_indexes`).

2. **AI Assistant Security Suite (`tests/test_assistant.py` — 7 passed)**
   - Verified role isolation, cross-USN privacy protection, prompt-injection/SQL-action refusal, PII omission in Gemini prompts, rate limiting (25 req/60s), and graceful fallbacks.

3. **LaTeX Certificate & Tamper Suite (`tests/test_certificate_latex.py` — 2 passed)**
   - Verified LaTeX escaping, 4 document types (`BONAFIDE`, `STUDY`, `TRANSFER`, `MARKS_CARD`), RBAC download checks, and SHA-256 tamper detection.

4. **End-to-End Portal Workflow Suite (`tests/test_workflows.py` — 15 passed)**
   - Verified registration, duplicate USN rejection, email verification, password reset, HOD/Principal/Admin approval & rejection workflows, QR verification, PDF tamper detection, certificate revocation, audit log export, bulk CSV import, and encrypted admin backups.

---

## Remaining Production Notes
- Local development runs over HTTP (`FORCE_HTTPS=false`, `SESSION_COOKIE_SECURE=false`). In production, deploy behind a TLS reverse proxy (Nginx/Caddy) and enable both flags per `DEPLOYMENT_SECURITY_CHECKLIST.md`.
- Note: `pip-audit` covers Python packages; frontend Bootstrap/FontAwesome CDNs are loaded via HTTPS.
