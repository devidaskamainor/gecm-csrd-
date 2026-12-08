# Centralized Students Records and Document Issuance System

A full-stack institutional portal built with **Python (Flask)**, **MySQL 8.0**, **HTML5/CSS3**, **JavaScript**, and **Bootstrap 5**, inspired by the layout, navigation, and structured user experience of the Karnataka State Scholarship Portal (`https://ssp.karnataka.gov.in/`).

## Features
- **Four Role-Based Portals:** Student, Head of Department (HOD), Principal, and Admin Staff.
- **Multi-Level Approval Workflow:** `Submitted → HOD Review → Principal Approval → Admin Processing → Document Issued`.
- **Visual Application Progress Tracker:** Real-time 5-stage tracker with responsible authority, timestamps, and remarks.
- **Automatic PDF Certificate Generation:** ReportLab-powered PDFs for Bonafide Certificate, Study Certificate, Transfer Certificate, and Marks Card, with Admin preview and custom PDF upload support.
- **QR Code Certificate Verification:** Unique Verification ID and scannable QR code embedded on every issued PDF, backed by a public `/verify` page with masked USN privacy.
- **Admin Analytics Dashboard:** Interactive Chart.js visualizations for department-wise students, semester distribution, document-type requests, and monthly trends.
- **Security:** Password hashing (`werkzeug.security`), CSRF protection, RBAC decorators, parameterized SQL queries, secure file uploads, and session expiration.

## Project Structure
```
├── app.py
├── config.py
├── requirements.txt
├── SSP_REFERENCE_ANALYSIS.md
├── database/
│   ├── db_connection.py
│   ├── schema.sql
│   └── seed.py
├── routes/
│   ├── public_routes.py
│   ├── auth_routes.py
│   ├── student_routes.py
│   ├── hod_routes.py
│   ├── principal_routes.py
│   └── admin_routes.py
├── services/
│   ├── application_service.py
│   ├── approval_service.py
│   ├── document_service.py
│   ├── notification_service.py
│   └── security.py
├── templates/
├── static/
└── tests/
    └── test_workflows.py
```

## Setup Instructions
1. Create and activate the virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and set your MySQL credentials (`MYSQL_USER`, `MYSQL_PASSWORD`, `SECRET_KEY`).
3. Initialize the MySQL database and seed demo data:
   ```powershell
   python -m database.seed
   ```
4. Run the application:
   ```powershell
   python app.py
   ```
   Open `http://127.0.0.1:5000` in your browser.
5. Run automated end-to-end tests:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```

## LaTeX Certificate Engine (TeX Live Setup)
Certificates are compiled from the fixed template [certificate/certificate_template.tex](certificate/certificate_template.tex) using `pdflatex` (with an automatic ReportLab fallback if `pdflatex` is not installed on the host).

To enable native `pdflatex` compilation on the server:
- **Linux (Ubuntu/Debian):**
  ```bash
  sudo apt-get update
  sudo apt-get install -y texlive-latex-base texlive-latex-extra texlive-pictures
  # Required LaTeX packages: qrcode, tikz, tabularx, seqsplit, eso-pic, microtype
  ```
- **Windows:** Install **TeX Live** or **MiKTeX** and ensure `pdflatex` is on `PATH` with packages `qrcode`, `tikz` (`pgf`), `tabularx`, `seqsplit`, `eso-pic`, and `microtype`.

## Demo Login Credentials
| Role | Portal URL | Username / USN | Password |
| :--- | :--- | :--- | :--- |
| **Student (CSE)** | `/login/student` | `1VI23CS001` | `Student@123` |
| **Student (CSE)** | `/login/student` | `1VI23CS002` | `Student@123` |
| **Student (AI & DS)** | `/login/student` | `1VI23AD005` | `Student@123` |
| **HOD (CSE)** | `/login/hod` | `hod_cse` | `Hod@123` |
| **HOD (AI & DS)** | `/login/hod` | `hod_aids` | `Hod@123` |
| **Principal** | `/login/principal` | `principal` | `Principal@123` |
| **Admin Staff** | `/login/admin` | `admin` | `Admin@123` |
