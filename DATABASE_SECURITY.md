# Database Security & Indexing — GECM Portal

## 1. Parameterized Queries & SQL Injection Prevention
- All database access in `routes/*.py` and `services/*.py` uses `mysql-connector-python` parameterized `%s` placeholders via `query_one`, `query_all`, `execute_write`, and explicit transactions (`get_db_connection(commit=True)`).
- Dynamic table/column identifiers (e.g., `backup_service.py`) are restricted to `SHOW TABLES` / `INFORMATION_SCHEMA` metadata, never user input.

## 2. Versioned Schema Migrations (`database/migrate.py`)
- Migrations are tracked in `schema_migrations (version, description, applied_at)`:
  - `001_initial_hardening`: Added `audit_logs`, `certificate_verifications` hash/revocation columns, `students` parent columns.
  - `002_auth_lockout_2fa`: Added `session_version`, `failed_login_attempts`, `locked_until`, `totp_enabled`, `totp_secret_enc`, `totp_recovery_hashes` to `users`.
  - `003_security_indexes`: Added targeted composite and hash indexes without dropping or recreating existing tables/records.
- Command: `.\.venv\Scripts\python.exe -m database.migrate`

## 3. Security & Performance Indexes Added
| Table | Index Name | Columns | Purpose |
|---|---|---|---|
| `document_applications` | `idx_app_doctype_status` | `(document_type_id, status)` | Fast filtering by document category and workflow status |
| `document_applications` | `idx_app_status_submitted` | `(status, submitted_at)` | Fast SLA aging and oldest-pending queue sorting |
| `hod_approvals` | `idx_hod_user_decision` | `(hod_user_id, decision)` | Fast HOD decision audit queries |
| `principal_approvals` | `idx_principal_user_decision` | `(principal_user_id, decision)` | Fast Principal decision audit queries |
| `certificate_verifications` | `idx_verif_sha256` | `(sha256_hash)` | Fast cryptographic verification lookup |
| `certificate_verifications` | `idx_verif_pdf_hash` | `(pdf_file_hash)` | Fast drag-and-drop PDF tamper verification |

## 4. Least Privilege Recommendation for Production
- Development uses `.env` MySQL credentials. For production, create a dedicated least-privilege MySQL user (`gecm_app`) granted only `SELECT, INSERT, UPDATE, DELETE` on `student_records_db` (and run `database/migrate.py` under a separate migration user).
