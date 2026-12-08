# Multi-Level Document Approval Workflow & Principal Digital Verification Report

**Date:** 2026-12-08  
**Project:** Centralized Students Records and Document Issuance System (GECM)

---

## 1. Existing vs. New Workflow Implemented

- **Previous Workflow:** Student → HOD → Principal (auto-issued PDF immediately) → Student Download.
- **New 6-Stage Workflow:**
  **`STUDENT` (`submitted`) → `HOD` (`hod_approved`) → `PRINCIPAL FIRST APPROVAL` (`principal_approved`) → `ADMIN OFFICE VERIFICATION` (`admin_verified`) → `PRINCIPAL FINAL DIGITAL VERIFICATION` (`principal_digitally_verified` → `issued`) → `STUDENT DOWNLOAD`**

---

## 2. Database Changes (`database/migrate.py` — Migration `005_six_stage_principal_digital_verification`)

- **`document_applications`**:
  - Extended `status` ENUM to include `'admin_verified'` and `'principal_digitally_verified'`.
  - Extended `current_stage` ENUM to include `'principal_final_verification'`.
- **`application_status_history`**:
  - Added `previous_status` and `new_status` columns so every transition logs previous/new status, actor, role, timestamp, and remarks.
- **`admin_verifications`**:
  - Tracks Admin Office verification decisions (`verified`, `returned`), remarks, and `returned_to_stage`.
- **`principal_final_verifications`**:
  - Tracks Principal final digital verification decisions (`verified`, `rejected`, `returned`), `signature_ref`, `signature_method`, and `verified_at`.
- **`issued_documents`**:
  - Added `digital_signature_ref`, `digital_signature_method`, and `principal_verified_at`.

---

## 3. Files Modified

- `database/migrate.py` (Migration `005`)
- `app.py` (updated `status_badge` for `admin_verified` and `principal_digitally_verified`)
- `services/approval_service.py`:
  - `principal_decide()` now performs **Principal First Approval** and forwards to Admin Office (`principal_approved` / `admin_processing`).
  - Added `admin_verify_decide()` for **Stage 4: Admin Office Verification** (`admin_verified` / `principal_final_verification`, or `returned_for_clarification`).
  - Added `principal_final_verify_decide()` for **Stage 5 & 6: Principal Final Digital Verification & Issuance**.
- `services/application_service.py` (updated 6-stage `build_tracker_stages()` timeline)
- `services/certificate_service.py` (enforces `status == 'admin_verified'` before generation, records `principal_final_verifications` and signature metadata)
- `services/document_service.py` & `certificate/certificate_template.tex`:
  - Preserved the reference PDF layout (A4, navy/gold borders, GECM watermark, Ref No / Application ID / Date, underlined title, body text, bottom-left QR + SHA-256).
  - Added the official **VTU logo** (`static/images/vtu_logo.jpg`) on the **RIGHT SIDE** of the header with preserved aspect ratio.
  - Added the **Authorized Electronic Verification** box for the Principal on the **RIGHT SIDE** above the QR/SHA-256 block (displaying Principal name, designation, verification timestamp, and `Seal: SIG-...`).
- `routes/admin_routes.py`, `templates/admin/process_document.html`:
  - Admin Office inspects full student/parent/academic/HOD/Principal-Stage-1 details, previews draft PDF, and verifies & forwards to Principal (or returns with mandatory remarks). Admin cannot issue final PDFs or sign as Principal.
- `routes/principal_routes.py`, `templates/principal/dashboard.html`, `templates/principal/application_detail.html`:
  - Added dedicated **"Pending Final Digital Verification"** queue on the Principal Dashboard and Stage 5 verification controls on the detail page.
- `tests/test_certificate_latex.py`, `tests/test_workflows.py`:
  - Updated end-to-end tests for the 6-stage workflow and added stage-skipping/RBAC checks.

---

## 4. Digital Signature Implementation & Remaining Configuration

- **Implemented Mechanism (`HMAC-SHA256-ELECTRONIC-APPROVAL`):**
  - Upon Principal final digital verification, the backend computes an HMAC-SHA256 seal (`SIG-...`) binding the application ID, Principal user ID, timestamp, and `Config.HASH_SALT`, embeds it on the right side of the PDF alongside the SHA-256 certificate hash and QR code, and stores `digital_signature_ref` and `principal_verified_at` in MySQL.
- **Limitation / Configuration Requirement:**
  - Cryptographic X.509 / PKCS#7 PDF-level signing (such as eMudhra/DSC `.pfx` hardware token or `pyHanko` signing) is **not configured** because no institutional `.pfx` signing certificate or HSM is present. The portal therefore labels the block clearly as **Authorized Electronic Verification** rather than fabricating a physical or PKCS#7 signature.

---

## 5. Verification Results

- **Full Pytest Suite (`.\.venv\Scripts\python.exe -m pytest -v`):** **42 passed, 0 failed** (26.49s), covering:
  - Complete 6-stage workflow (`Student → HOD → Principal First Approval → Admin Office Verification → Principal Final Digital Verification → Issued → Student Download`)
  - All 4 document types (`BONAFIDE`, `STUDY`, `TRANSFER`, `MARKS_CARD`) rendered with VTU logo & right-side Principal verification block (`docs/samples/*.pdf`)
  - Stage-skipping prevention (Admin cannot issue; Principal cannot final-verify before Admin verification; Student cannot download before issuance)
  - Cross-department HOD isolation, cross-student isolation, QR & PDF SHA-256 tamper verification.
