# Student Registration Validation & Identity Verification Report

**Date:** 2026-12-08  
**Project:** Centralized Students Records and Document Issuance System (GECM)

---

## 1. Features Implemented

1. **Strict USN Validation (`services/validators.py`, `routes/auth_routes.py`, `templates/auth/register.html`)**
   - Enforces `^[0-9][A-Z]{2}[0-9]{2}[A-Z]{2}[0-9]{3}$` (example: `4HG24CS013`) on both frontend and backend.
   - Automatically normalizes lowercase to uppercase (`4hg24cs013` → `4HG24CS013`).
   - Rejects spaces, special characters, numeric-only, and alphabet-only inputs.
   - Live availability check via `POST /api/register/check-usn` returns `"Format validated (not institution-verified — no external institutional roster connected)"`.

2. **Title & Alphabetic Name Validation (`services/validators.py`, `templates/auth/register.html`)**
   - Added separate `Title *` dropdown (`Mr.`, `Ms.`, `Mrs.`, `Other / Prefer not to specify`), never auto-derived from gender.
   - Enforces alphabetic-only name rules (spaces, hyphens, apostrophes allowed; digits and invalid symbols rejected; extra spaces collapsed; length 2–120 chars) for both **Student Full Name** and **Parent / Guardian Name** + **Relationship** (`S/o`, `D/o`, `W/o`, `C/o`).

3. **Real Email Validation & Email OTP Verification (`services/validators.py`, `services/otp_service.py`, `routes/auth_routes.py`)**
   - Syntax validation, lowercase normalization, disposable/temporary email domain blocking, DNS MX/A record lookup via `dnspython` (`check_email_domain_mx`), and duplicate email check.
   - 6-digit Email OTP (`POST /api/register/email-otp/send` and `/api/register/email-otp/verify`) stored as SHA-256 hashes in `registration_otps` with 10-minute expiry (`OTP_EXPIRY_MINUTES=10`), 60-second resend cooldown (`OTP_RESEND_COOLDOWN_SECONDS=60`), max 5 attempts (`OTP_MAX_ATTEMPTS=5`), and single-use consumption (`consumed_at`).

4. **Indian Mobile Number Validation & SMS OTP Support (`services/validators.py`, `services/otp_service.py`)**
   - Accepts 10-digit Indian mobile numbers (`^[6-9][0-9]{9}$`) with optional `+91`/`91` prefix, normalized to 10 digits.
   - Rejects alphabetic characters, invalid lengths, and repeated-digit fakes.
   - Checks duplicates in `students.mobile`.
   - Real SMS OTP endpoints (`POST /api/register/mobile-otp/send`, `/api/register/mobile-otp/verify`) dispatch via configured `SMS_PROVIDER` (`twilio` or `webhook`); when `SMS_PROVIDER=none`, returns `503` honestly and displays `"SMS OTP provider not configured — format validated only (not SMS-verified)"`.

5. **DOB, Academic Consistency, Password & Consent (`services/validators.py`, `routes/auth_routes.py`, `templates/auth/register.html`)**
   - DOB prevents future/impossible dates and enforces `MIN_STUDENT_AGE_YEARS=16`.
   - Department validated against `departments` table; semester `1..8`; academic year `YYYY-YY` validated; admission year `<= academic_year` start year.
   - Password enforces 8+ chars, uppercase, lowercase, digit, special character, common-password rejection, Argon2id hashing, and Show/Hide toggles.
   - Requires separate Terms & Conditions and Privacy Policy checkboxes (`agree_terms=yes`, `agree_privacy=yes`), storing `terms_accepted_at` and `policy_version` (`2026.1`).
   - Registration runs inside a MySQL transaction with `IntegrityError` handling for concurrent duplicates.

---

## 2. Files Modified / Added

- `database/migrate.py` (Migration `004_strict_registration_otp`: added `students.title`, `students.mobile_verified`, `students.terms_accepted_at`, `students.policy_version`, and `registration_otps` table)
- `config.py`, `.env.example`, `requirements.txt` (added `dnspython>=2.6.0`, OTP/DOB/Policy/SMS env settings)
- `services/validators.py` (strict USN, title, name, email+MX+disposable, Indian mobile, DOB, academic consistency, password complexity)
- `services/otp_service.py` (new hashed OTP lifecycle + SMTP email + optional SMS provider dispatch)
- `routes/auth_routes.py` (added `/api/register/check-usn`, `/api/register/email-otp/*`, `/api/register/mobile-otp/*`, and hardened `POST /register`)
- `templates/auth/register.html` (10-step progress bar, field-level feedback, OTP verification UI, password visibility toggles, disabled submit until valid)
- `tests/test_registration_validation.py` (new dedicated registration & OTP test suite)
- `tests/test_workflows.py` (updated legacy `/register` test payloads to include required `title`, `parent_name`, `agree_terms`, `agree_privacy`)

---

## 3. Test Results

- **Full Pytest Suite (`.\.venv\Scripts\python.exe -m pytest -v`)**: **41 passed, 0 failed** (32.29s):
  - `tests/test_registration_validation.py`: 5/5 passed (USN, Student/Parent Name, Email/Mobile/DOB/Academic/Password, Email & Mobile OTP lifecycle, end-to-end & direct API bypass blocks).
  - `tests/test_workflows.py`: 15/15 passed.
  - `tests/test_security_hardening.py`: 6/6 passed.
  - `tests/test_security_verification.py`: 6/6 passed.
  - `tests/test_assistant.py`: 7/7 passed.
  - `tests/test_certificate_latex.py`: 2/2 passed.

---

## 4. Provider Configuration & Blocked Features

- **Email OTP (Working):** Configured via Gmail SMTP (`MAIL_SERVER=smtp.gmail.com`, `MAIL_PORT=587`, `MAIL_USE_TLS=true`, `MAIL_USERNAME`, `MAIL_PASSWORD` in `.env`).
- **Mobile SMS OTP (Blocked in Local Dev unless Configured):** `.env` currently has no SMS provider (`SMS_PROVIDER=none`). To enable live SMS OTP verification, configure `SMS_PROVIDER=twilio` (with `SMS_ACCOUNT_SID`, `SMS_API_KEY`, `SMS_SENDER_ID`) or `SMS_PROVIDER=webhook` (with `SMS_API_URL`, `SMS_API_KEY`) in `.env`.
- **USN Institutional Roster Verification (Informational):** No external VTU/college student roster API is connected; USN is strictly format-validated and checked for database uniqueness.
