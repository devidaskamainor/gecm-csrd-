# Production Deployment Security Checklist — GECM Portal

Before deploying the GECM Portal to a production server:

- [ ] Set a strong random `SECRET_KEY` (at least 32 random bytes) in `.env`.
- [ ] Set a dedicated `BACKUP_ENCRYPTION_KEY` in `.env` (separate from `SECRET_KEY`) and store a copy offline.
- [ ] Set `FLASK_ENV=production` and run behind a production WSGI server (e.g., Gunicorn / Waitress) + TLS reverse proxy (Nginx / Caddy).
- [ ] Enable HTTPS flags in `.env` once TLS certificates are configured:
  - `FORCE_HTTPS=true`
  - `SESSION_COOKIE_SECURE=true`
  (This also activates `Strict-Transport-Security: max-age=31536000; includeSubDomains`.)
- [ ] Configure a dedicated least-privilege MySQL user (`SELECT, INSERT, UPDATE, DELETE` on `student_records_db` only—do not use `root`).
- [ ] Change all default/demo passwords (`Admin@123`, `Principal@123`, `Hod@123`) and enable TOTP 2FA on privileged accounts (`/account/settings`).
- [ ] Set `HASH_SALT` to a strong random institutional salt and never commit `.env` to version control.
- [ ] Configure `MAIL_SERVER=smtp.gmail.com`, `MAIL_PORT=587`, `MAIL_USE_TLS=true`, `MAIL_USERNAME`, and an App Password in `.env`.
- [ ] Keep `GEMINI_API_KEY` exclusively in `.env` on the backend.
- [ ] Schedule periodic encrypted backups and test restoration (`BACKUP_AND_RECOVERY.md`).
