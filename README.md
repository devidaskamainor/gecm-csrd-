# Centralized Students Records and Document Issuance System (GECM)

A full-stack institutional academic records and certificate issuance portal for **Government Engineering College, Mosalehosahalli (GECM)**, built with **Python (Flask)**, **MySQL 8.0**, **HTML5/CSS3**, **JavaScript**, and **Bootstrap 5**, inspired by the layout and accessibility standards of the Karnataka State Scholarship Portal (`https://ssp.karnataka.gov.in/`).

---

## Key Features

- **Four Role-Based Portals:** Student, Head of Department (HOD), Principal, and Admin Staff with strict server-side RBAC and department/record isolation.
- **6-Stage Document Approval Workflow:**
  `Student Submitted → HOD Review → Principal First Approval → Admin Office Verification → Principal Final Digital Verification → Document Issued`
  - **Principal Two-Stage Authority:** Principal performs initial approval (forwarding to Admin Office for record verification) and **Final Digital Verification** (in the dedicated *Pending Final Digital Verification* queue) before PDF issuance.
  - **Admin Office Verification:** Verifies student/academic records and forwards to Principal or returns with mandatory remarks; cannot issue final PDFs or sign on behalf of the Principal.
- **Official PDF Certificate Generation:**
  - Supports **Bonafide Certificate**, **Study Certificate**, **Transfer Certificate**, and **Marks Card**.
  - Renders the official GECM layout with Karnataka & VTU header logos, GECM watermark, bottom-left QR code + SHA-256 fingerprint, and right-side **Authorized Electronic Verification** seal (`HMAC-SHA256`) via LaTeX (`pdflatex`) or ReportLab.
- **Public Verification & PDF Tamper Check (`/verify`):**
  - Verify certificates by Verification ID, QR code, or **Drag-and-Drop PDF upload** (live SHA-256 hash comparison + revocation status check).
- **Strict Student Registration & Identity Verification (`/register`):**
  - Enforces GECM VTU USN regex (`^4HG\d{2}[A-Z]{2}\d{3}$`), uppercase normalization, and USN component parsing.
  - Separate Title + alphabetic-only Student & Parent/Guardian Name validation, Indian mobile validation (`^[6-9][0-9]{9}$`), DOB minimum-age check, academic consistency checks, and Terms/Privacy consent logging.
  - Email syntax, disposable-domain blocking, DNS MX verification (`dnspython`), and **6-digit Email OTP verification** via SMTP (plus configurable SMS OTP provider support).
- **GECM Smart Assistant:**
  - Floating bottom-right AI chatbot powered by **Google's Gemini API free tier** (`google-genai` SDK) with PII minimization, prompt-injection guardrails, rate limiting, English/Kannada support, and a built-in knowledge-base + role-scoped live DB fallback.
- **Security Hardening:**
  - **Argon2id** password hashing (`argon2-cffi`), **RFC 6238 TOTP 2FA** with QR enrollment & single-use recovery codes, progressive account lockout, backend idle timeout, `session_version` invalidation on password/2FA changes, CSRF protection, magic-byte file upload validation, canonical path-traversal protection, HTTP security headers (CSP, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, conditional HSTS), and **Fernet-encrypted `.sql.enc` database backups** with SHA-256 integrity verification.
- **Admin Analytics, Audit Logs & Bulk CSV Onboarding:**
  - Chart.js analytics (`/api/admin/analytics`), immutable `audit_logs` with CSV export, and VTU USN-validated bulk student CSV import.

---

## Project Structure

```text
├── app.py
├── config.py
├── requirements.txt
├── .env.example
├── certificate/
│   ├── certificate_template.tex
│   ├── data_example.tex
│   └── logo.png
├── database/
│   ├── db_connection.py
│   ├── migrate.py
│   ├── schema.sql
│   └── seed.py
├── routes/
│   ├── admin_routes.py
│   ├── assistant_routes.py
│   ├── auth_routes.py
│   ├── hod_routes.py
│   ├── principal_routes.py
│   └── public_routes.py
│   └── student_routes.py
├── services/
│   ├── application_service.py
│   ├── approval_service.py
│   ├── assistant_service.py
│   ├── audit_service.py
│   ├── backup_service.py
│   ├── certificate_service.py
│   ├── document_service.py
│   ├── email_service.py
│   ├── logger.py
│   ├── notification_service.py
│   ├── otp_service.py
│   ├── rate_limiter.py
│   ├── security.py
│   └── validators.py
├── templates/
├── static/
└── tests/
    ├── test_assistant.py
    ├── test_certificate_latex.py
    ├── test_registration_validation.py
    ├── test_security_hardening.py
    ├── test_security_verification.py
    └── test_workflows.py
```

---

## Setup Instructions

1. **Create and activate a virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   Copy `.env.example` to `.env` and set your MySQL credentials (`MYSQL_USER`, `MYSQL_PASSWORD`, `SECRET_KEY`), optional Gmail SMTP (`MAIL_SERVER=smtp.gmail.com`, `MAIL_USERNAME`, `MAIL_PASSWORD`), and optional `GEMINI_API_KEY`.

3. **Initialize database, seed staff accounts, and run migrations:**
   ```powershell
   .\.venv\Scripts\python.exe -m database.seed
   .\.venv\Scripts\python.exe -m database.migrate
   ```

4. **Start the application:**
   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
   Open `http://127.0.0.1:5000` in your browser.

5. **Run automated tests & dependency audit:**
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   .\.venv\Scripts\python.exe -m pip_audit
   ```

---

## LaTeX Certificate Engine (Optional TeX Live Setup)

Certificates are rendered from [certificate/certificate_template.tex](certificate/certificate_template.tex) using `pdflatex` when installed, with an automatic ReportLab renderer fallback in [services/document_service.py](services/document_service.py).

- **Linux (Ubuntu/Debian):**
  ```bash
  sudo apt-get update
  sudo apt-get install -y texlive-latex-base texlive-latex-extra texlive-pictures
  # Required packages: qrcode, tikz, tabularx, seqsplit, eso-pic, microtype
  ```
- **Windows:** Install **TeX Live** or **MiKTeX** and ensure `pdflatex` is on `PATH`.

---

## Staff Demo Credentials

| Role | Portal URL | Username | Password |
| :--- | :--- | :--- | :--- |
| **HOD (CSE — Dr. Raghu MN)** | `/login/hod` | `hod_cse` | `Hod@123` |
| **HOD (AI & DS)** | `/login/hod` | `hod_aids` | `Hod@123` |
| **HOD (ECE)** | `/login/hod` | `hod_ece` | `Hod@123` |
| **Principal (Dr. Rajanna S)** | `/login/principal` | `principal` | `Principal@123` |
| **Admin Staff** | `/login/admin` | `admin` | `Admin@123` |

*Students can register directly at `/register` using a valid GECM VTU USN (`^4HG\d{2}[A-Z]{2}\d{3}$`).*

---

## Documentation Reports

- [SECURITY_AUDIT_REPORT.md](SECURITY_AUDIT_REPORT.md) & [SECURITY_IMPLEMENTATION_REPORT.md](SECURITY_IMPLEMENTATION_REPORT.md)
- [SECURITY_VERIFICATION_REPORT.md](SECURITY_VERIFICATION_REPORT.md) & [SECURITY_TEST_RESULTS.md](SECURITY_TEST_RESULTS.md)
- [RBAC_PERMISSION_MATRIX.md](RBAC_PERMISSION_MATRIX.md) & [DATABASE_SECURITY.md](DATABASE_SECURITY.md)
- [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md) & [DEPLOYMENT_SECURITY_CHECKLIST.md](DEPLOYMENT_SECURITY_CHECKLIST.md)
- [DOCUMENT_WORKFLOW_IMPLEMENTATION_REPORT.md](DOCUMENT_WORKFLOW_IMPLEMENTATION_REPORT.md)
- [STUDENT_REGISTRATION_VALIDATION_REPORT.md](STUDENT_REGISTRATION_VALIDATION_REPORT.md) & [USN_VALIDATION_REPORT.md](USN_VALIDATION_REPORT.md)
- [AI_ASSISTANT_IMPLEMENTATION.md](AI_ASSISTANT_IMPLEMENTATION.md)
