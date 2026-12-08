# Backup & Recovery Guide — GECM Portal

## 1. Encrypted Backup Storage (`services/backup_service.py`)
- Backups are stored in `backups/` (outside public web directories and excluded in `.gitignore`).
- `create_database_backup(encrypt=True)` creates:
  - `backup_student_records_db_YYYYMMDD_HHMMSS.sql.enc`: AES-128-CBC + HMAC-SHA256 authenticated encryption via `cryptography.fernet.Fernet` (key derived from `BACKUP_ENCRYPTION_KEY` or `SECRET_KEY`).
  - `backup_student_records_db_YYYYMMDD_HHMMSS.sql.enc.sha256`: SHA-256 integrity digest.
- Retention policy: `BACKUP_RETENTION_DAYS=14`, `BACKUP_MAX_FILES=20` (automatically removes expired `.sql` / `.sql.enc` and `.sha256` files).

## 2. Integrity Verification
- Admins can click **Verify** in `/admin/backups` (`POST /admin/backups/verify/<filename>`) or run `verify_backup_integrity(filename)` to verify both the `.sha256` digest and Fernet decryptability before downloading or restoring.

## 3. Restoration Procedure
1. Verify integrity of the target `.sql.enc` file in `/admin/backups`.
2. Decrypt the `.sql.enc` file on a secure admin workstation using `get_fernet(BACKUP_ENCRYPTION_KEY).decrypt(...)` to `restore.sql`.
3. Stop the Flask application server.
4. Restore into MySQL 8.0:
   ```bash
   mysql -u <admin_user> -p student_records_db < restore.sql
   ```
5. Securely delete `restore.sql`, restart Flask, and verify login + `/verify`.
