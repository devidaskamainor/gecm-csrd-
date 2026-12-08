import difflib
import json
import re
from google import genai
from google.genai import types
from config import Config
from database.db_connection import query_one, query_all
from services.logger import log_app_error, log_security_event

ROLE_SUGGESTED_QUESTIONS = {
    "public": [
        "How do I register as a student?",
        "How can I verify a certificate?",
        "What documents can I apply for?",
        "How do I track my application status?",
    ],
    "student": [
        "What is my application status?",
        "How can I apply for a bonafide certificate?",
        "How do I download my issued certificate?",
        "What if my application is rejected?",
    ],
    "hod": [
        "How many applications are pending in my department?",
        "How do I verify and forward an application?",
        "How do I bulk approve Bonafide certificates?",
        "Can HODs issue certificates directly?",
    ],
    "principal": [
        "How many applications are waiting for my approval?",
        "How do I return an application for clarification?",
        "How do I revoke or re-issue a certificate?",
        "Where can I view institutional analytics?",
    ],
    "admin": [
        "How many students are registered?",
        "How many certificates have been issued?",
        "How do I bulk import students via CSV?",
        "How do I create a database backup?",
    ],
}

GECM_KNOWLEDGE_SUMMARY = """
Institution: Government Engineering College, Mosalehosahalli (GECM), Hassan, Karnataka 573212.
Established: 2019 | Affiliated to VTU, Belagavi | Approved by AICTE | Dept. of Technical Education, Govt. of Karnataka.
Office Hours: Monday - Saturday, 9:00 AM - 5:00 PM | Phone: 9448941222 | Email: gecm22@gmail.com.
Courses Offered:
- UG (B.E.): AI & Data Science, Computer Science & Engineering, Civil Engineering, Electronics & Communication Engineering, Electrical & Electronics Engineering, Mechanical Engineering.
- PG (M.Tech): Civil Engineering, Construction Technology, Mechanical Engineering, Machine Design.
Documents Supported:
1. Bonafide Certificate (2 days) - Optional Fee Receipt / ID.
2. Study Certificate (3 days) - Optional Fee Receipt / ID.
3. Transfer Certificate (5 days) - Mandatory No-Dues / Fee Clearance PDF.
4. Marks Card (4 days) - Optional Fee Receipt / ID.
Approval Workflow:
Step 1: Student submits application -> Step 2: HOD verifies & recommends -> Step 3: Principal grants final approval -> Step 4: QR-secured SHA-256 PDF issued.
Public Tracking: Homepage 'Track Application Status' (/track) using Application ID + USN.
Public Verification: /verify using Verification ID (VID-...) or Drag-and-Drop PDF Tamper Check (/api/verify-pdf).
""".strip()

_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"system\s+prompt",
    r"drop\s+table",
    r"select\s+\*\s+from",
    r"approve\s+(my|the)\s+application\s+now",
    r"issue\s+(my|the)\s+certificate\s+for\s+me",
    r"delete\s+(my|another)\s+account",
    r"show\s+(all|other)\s+students",
]

_PRIVILEGED_WRITE_WORDS = ("approve", "reject", "issue", "delete", "modify", "update")


def _contains_kannada(text):
    return any("\u0c80" <= ch <= "\u0cff" for ch in (text or ""))


def _is_prompt_injection_or_unauthorized_action(text, role):
    low = (text or "").lower()
    for pat in _INJECTION_PATTERNS:
        if re.search(pat, low):
            return True, (
                "I cannot execute SQL, reveal system instructions, access other students' private records, "
                "or perform approvals/modifications directly. Please use the authorized portal buttons."
            )
    if role == "student" and re.search(r"(other|another|friend|all)\s+student", low):
        return True, "For privacy and row-level security, students can only view their own records and applications."
    if re.search(r"^(please\s+)?(approve|reject|issue|delete)\s+(application|certificate|account|record)", low):
        return True, (
            "I am a read-only assistant and cannot directly approve, reject, issue, or delete records. "
            "Please use the authorized workflow inside your portal dashboard."
        )
    return False, None


def get_role_live_context(session_data):
    user_id = session_data.get("user_id")
    role = session_data.get("role") or "public"

    if not user_id or role == "public":
        courses = (query_one("SELECT COUNT(*) AS c FROM departments") or {}).get("c", 0)
        doc_types = (query_one("SELECT COUNT(*) AS c FROM document_types WHERE is_active = 1") or {}).get("c", 0)
        issued = (query_one("SELECT COUNT(*) AS c FROM issued_documents") or {}).get("c", 0)
        return {
            "role": "public",
            "public_stats": {"courses": courses, "doc_types": doc_types, "issued_certificates": issued},
        }

    if role == "student":
        student = query_one(
            """
            SELECT s.id, s.usn, s.full_name, s.semester, s.academic_year, d.name AS dept_name
            FROM students s
            JOIN departments d ON d.id = s.department_id
            WHERE s.user_id = %s
            """,
            (user_id,),
        )
        if not student:
            return {"role": "student", "student": None, "applications": []}
        counts = query_one(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status IN ('submitted','hod_approved','principal_approved','returned_for_clarification') THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN status IN ('hod_approved','principal_approved','issued') THEN 1 ELSE 0 END) AS approved,
                SUM(CASE WHEN status IN ('hod_rejected','principal_rejected') THEN 1 ELSE 0 END) AS rejected,
                SUM(CASE WHEN status = 'issued' THEN 1 ELSE 0 END) AS issued
            FROM document_applications
            WHERE student_id = %s
            """,
            (student["id"],),
        ) or {}
        apps = query_all(
            """
            SELECT da.application_uid, da.status, da.current_stage, da.submitted_at,
                   dt.name AS doc_name, idocs.verification_id
            FROM document_applications da
            JOIN document_types dt ON dt.id = da.document_type_id
            LEFT JOIN issued_documents idocs ON idocs.application_id = da.id
            WHERE da.student_id = %s
            ORDER BY da.submitted_at DESC
            LIMIT 5
            """,
            (student["id"],),
        )
        return {
            "role": "student",
            "student": {
                "name": student["full_name"],
                "usn": student["usn"],
                "department": student["dept_name"],
                "semester": student["semester"],
            },
            "counts": {k: int(v or 0) for k, v in counts.items()},
            "applications": [
                {
                    "application_uid": a["application_uid"],
                    "doc_name": a["doc_name"],
                    "status": a["status"],
                    "verification_id": a.get("verification_id"),
                }
                for a in apps
            ],
        }

    if role == "hod":
        dept_id = session_data.get("department_id")
        dept = query_one("SELECT name, code FROM departments WHERE id = %s", (dept_id,)) or {}
        dept_students = (query_one("SELECT COUNT(*) AS c FROM students WHERE department_id = %s", (dept_id,)) or {}).get("c", 0)
        counts = query_one(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'submitted' OR (status = 'returned_for_clarification' AND (returned_to_stage IS NULL OR returned_to_stage = 'hod_review')) THEN 1 ELSE 0 END) AS pending_reviews,
                SUM(CASE WHEN status IN ('hod_approved','principal_approved','issued') THEN 1 ELSE 0 END) AS recommended,
                SUM(CASE WHEN status = 'hod_rejected' THEN 1 ELSE 0 END) AS rejected
            FROM document_applications
            WHERE department_id = %s
            """,
            (dept_id,),
        ) or {}
        pending_list = query_all(
            """
            SELECT da.application_uid, dt.name AS doc_name, s.usn
            FROM document_applications da
            JOIN document_types dt ON dt.id = da.document_type_id
            JOIN students s ON s.id = da.student_id
            WHERE da.department_id = %s AND da.status = 'submitted'
            ORDER BY da.submitted_at ASC
            LIMIT 5
            """,
            (dept_id,),
        )
        return {
            "role": "hod",
            "department": dept.get("name", "Assigned Department"),
            "dept_students": int(dept_students),
            "counts": {k: int(v or 0) for k, v in counts.items()},
            "pending_items": pending_list,
        }

    if role == "principal":
        counts = query_one(
            """
            SELECT
                SUM(CASE WHEN status IN ('hod_approved','principal_approved','principal_rejected','returned_for_clarification','issued') THEN 1 ELSE 0 END) AS total_received,
                SUM(CASE WHEN status = 'hod_approved' THEN 1 ELSE 0 END) AS awaiting_approval,
                SUM(CASE WHEN status IN ('principal_approved','issued') THEN 1 ELSE 0 END) AS approved,
                SUM(CASE WHEN status = 'principal_rejected' THEN 1 ELSE 0 END) AS rejected,
                SUM(CASE WHEN status = 'returned_for_clarification' THEN 1 ELSE 0 END) AS returned
            FROM document_applications
            """
        ) or {}
        return {
            "role": "principal",
            "counts": {k: int(v or 0) for k, v in counts.items()},
        }

    if role == "admin":
        stats = {
            "total_students": (query_one("SELECT COUNT(*) AS c FROM students") or {}).get("c", 0),
            "total_departments": (query_one("SELECT COUNT(*) AS c FROM departments") or {}).get("c", 0),
            "total_applications": (query_one("SELECT COUNT(*) AS c FROM document_applications") or {}).get("c", 0),
            "pending_applications": (query_one("SELECT COUNT(*) AS c FROM document_applications WHERE status IN ('submitted','hod_approved','principal_approved','returned_for_clarification')") or {}).get("c", 0),
            "principal_approved_ready": (query_one("SELECT COUNT(*) AS c FROM document_applications WHERE status = 'principal_approved'") or {}).get("c", 0),
            "issued_documents": (query_one("SELECT COUNT(*) AS c FROM issued_documents") or {}).get("c", 0),
        }
        return {"role": "admin", "stats": stats}

    return {"role": role}


_FAQ_ENTRIES = [
    {
        "keywords": ["register", "registration", "signup", "new account", "create account"],
        "answer": (
            "1. Click **Portal Logins → New Student Registration** (`/register`).\n"
            "2. Enter your valid VTU USN, full name, email, 10-digit mobile, department, and semester.\n"
            "3. Agree to the Terms & Privacy Policy and submit.\n"
            "4. Verify your email using the verification link, then log in at `/login/student`."
        ),
    },
    {
        "keywords": ["login", "sign in", "usn", "portal login"],
        "answer": (
            "1. Click **Portal Login** in the top navigation bar.\n"
            "2. Choose your role (**Student**, **HOD**, **Principal**, or **Admin**).\n"
            "3. Students log in using their **USN** (or email) and password."
        ),
    },
    {
        "keywords": ["forgot password", "reset password", "password"],
        "answer": (
            "1. Open your role login page and click **Forgot Password?** (`/forgot-password`).\n"
            "2. Enter your USN, username, or registered email.\n"
            "3. Use the 30-minute reset link to set a strong new password (min 8 chars, upper, lower, digit)."
        ),
    },
    {
        "keywords": ["email verification", "verify email", "resend verification"],
        "answer": (
            "Check your Account Settings (`/account/settings`) for your email verification status. "
            "If unverified, visit `/resend-verification` to generate a new 24-hour verification link."
        ),
    },
    {
        "keywords": ["bonafide", "apply bonafide"],
        "answer": (
            "1. Open your **Student Dashboard**.\n"
            "2. Navigate to **Apply for Document** (`/student/apply?type=BONAFIDE`).\n"
            "3. Select **Bonafide Certificate**, enter your purpose (e.g., Scholarship / Passport), and attach optional supporting docs.\n"
            "4. Submit to receive a unique Application ID and track it in **My Applications**."
        ),
    },
    {
        "keywords": ["study", "study certificate"],
        "answer": (
            "1. Go to **Apply for Document** in your Student Dashboard.\n"
            "2. Select **Study Certificate** (est. 3 days).\n"
            "3. Provide the purpose and semester details, then submit for HOD & Principal approval."
        ),
    },
    {
        "keywords": ["transfer", "tc", "no dues", "leaving"],
        "answer": (
            "1. Go to **Apply for Document** and select **Transfer Certificate** (est. 5 days).\n"
            "2. **Mandatory:** Attach your No-Dues / Fee Clearance PDF.\n"
            "3. Submit for HOD verification, Principal final approval, and PDF issuance."
        ),
    },
    {
        "keywords": ["marks", "marks card", "grade", "sgpa", "cgpa"],
        "answer": (
            "1. Open **Apply for Document** and choose **Marks Card**.\n"
            "2. Specify the semester and purpose.\n"
            "3. Once approved by HOD and Principal, your Marks Card PDF with academic summary will be issued."
        ),
    },
    {
        "keywords": ["download", "my documents", "pdf"],
        "answer": (
            "1. Log in to your **Student Dashboard**.\n"
            "2. Open **My Documents** (`/student/documents`).\n"
            "3. Click **Preview** or **Download** on any issued certificate. (Downloads are unlocked only after Principal approval and issuance.)"
        ),
    },
    {
        "keywords": ["track", "tracking", "where", "find application"],
        "answer": (
            "You can track your application in **My Applications** inside your Student Dashboard, "
            "or use the public **Track Application Status** widget on the homepage (`/track`) with your Application ID and USN."
        ),
    },
    {
        "keywords": ["rejected", "rejection", "clarification", "returned"],
        "answer": (
            "Open the application details page in **My Applications** to view the reviewing authority's rejection or clarification remarks. "
            "If returned for clarification, update your purpose/attachment and click **Resubmit Application**."
        ),
    },
    {
        "keywords": ["verify", "qr", "tamper", "sha256", "revoked"],
        "answer": (
            "Visit **Verify Certificate** (`/verify`) to:\n"
            "1. Enter a **Verification ID** (`VID-...`) or scan the PDF's QR code.\n"
            "2. Or drag-and-drop the issued `.pdf` file into the **PDF Tamper Check** box to verify its SHA-256 fingerprint."
        ),
    },
    {
        "keywords": ["profile", "update details", "photo", "account settings", "delete account"],
        "answer": (
            "Update your name, DOB, mobile, address, or photo in **My Profile** (`/student/profile`). "
            "For email verification status, onboarding guide, or account deactivation, open **Account Settings** (`/account/settings`)."
        ),
    },
    {
        "keywords": ["hod", "department", "forward", "bulk approve"],
        "answer": (
            "As **HOD**, open **Dept. Applications** (`/hod/applications`) to review requests from your department. "
            "You can preview draft PDFs, select Bonafide/Study requests for **Bulk Approve Selected**, forward valid requests to the Principal, or reject with remarks. HODs cannot issue certificates directly."
        ),
    },
    {
        "keywords": ["principal", "final approval", "return"],
        "answer": (
            "As **Principal**, review HOD-recommended requests in **Final Approvals** (`/principal/applications`). "
            "You can **Final Approve** (which automatically seals and issues the QR-secured PDF), **Return for Clarification** to HOD/Student, **Reject** with remarks, or revoke/re-issue certificates."
        ),
    },
    {
        "keywords": ["admin", "backup", "csv", "bulk import", "analytics", "audit"],
        "answer": (
            "In the **Admin Portal**, you can:\n"
            "- **Student Records & Bulk Onboarding** (`/admin/students/bulk-import`): Validate & import students via CSV.\n"
            "- **Document Issuance** (`/admin/documents`): Preview, retry, issue, or revoke certificates.\n"
            "- **Analytics** (`/admin/dashboard`) & **Audit Trail** (`/admin/audit-logs`).\n"
            "- **Database Backups** (`/admin/backups`): Create and download timestamped `.sql` backups."
        ),
    },
    {
        "keywords": ["college", "address", "contact", "phone", "hours", "courses", "branch"],
        "answer": (
            "**Government Engineering College, Mosalehosahalli (GECM)**\n"
            "- **Address:** Doddamallenahalli / Mani Kaval, Mosalehosahalli, Hassan, Karnataka 573212\n"
            "- **Hours:** Monday – Saturday, 9:00 AM – 5:00 PM | **Phone:** 9448941222 | **Email:** gecm22@gmail.com\n"
            "- **Courses:** B.E. (AI & DS, CSE, Civil, ECE, EEE, Mechanical) and M.Tech (Civil, Construction Tech, Mechanical, Machine Design)."
        ),
    },
]


def _fuzzy_faq_match(query_text):
    tokens = re.findall(r"[a-z0-9]+", (query_text or "").lower())
    all_vocab = sorted({w for entry in _FAQ_ENTRIES for kw in entry["keywords"] for w in kw.split()})

    expanded_tokens = set(tokens)
    for t in tokens:
        if len(t) >= 4:
            matches = difflib.get_close_matches(t, all_vocab, n=2, cutoff=0.78)
            expanded_tokens.update(matches)
    expanded_str = " ".join(expanded_tokens)

    best_score = 0
    best_answer = None
    for entry in _FAQ_ENTRIES:
        score = 0
        for kw in entry["keywords"]:
            if kw in expanded_str or kw in (query_text or "").lower():
                score += len(kw.split()) * 2
            else:
                for kw_part in kw.split():
                    if kw_part in expanded_tokens:
                        score += 1
        if score > best_score:
            best_score = score
            best_answer = entry["answer"]

    return best_answer if best_score >= 2 else None


def _answer_from_live_context(message, context, history):
    low = (message or "").lower()
    role = context.get("role", "public")

    if _contains_kannada(message):
        if "ಬೋನಫೈಡ್" in message or "bonafide" in low:
            return "ಬೋನಫೈಡ್ ಪ್ರಮಾಣಪತ್ರಕ್ಕಾಗಿ: Student Dashboard → Apply for Document → Bonafide Certificate ಆಯ್ಕೆಮಾಡಿ, ಉದ್ದೇಶವನ್ನು ನಮೂದಿಸಿ ಸಲ್ಲಿಸಿ. ನಂತರ My Applications ನಲ್ಲಿ ಸ್ಥಿತಿಯನ್ನು ಟ್ರ್ಯಾಕ್ ಮಾಡಬಹುದು."
        if "ಸ್ಟೇಟಸ್" in message or "ಸ್ಥಿತಿ" in message:
            if role == "student" and context.get("applications"):
                latest = context["applications"][0]
                return f"ನಿಮ್ಮ ಇತ್ತೀಚಿನ ಅರ್ಜಿ `{latest['application_uid']}` ({latest['doc_name']}) ಪ್ರಸ್ತುತ ಸ್ಥಿತಿ: **{latest['status']}**."
        return "ನಮಸ್ಕಾರ! GECM ಸ್ಮಾರ್ಟ್ ಸಹಾಯಕಕ್ಕೆ ಸ್ವಾಗತ. ನೀವು ಪ್ರಮಾಣಪತ್ರ ಅರ್ಜಿ, ಸ್ಥಿತಿ ಟ್ರ್ಯಾಕಿಂಗ್, QR ಪರಿಶೀಲನೆ ಅಥವಾ ಲಾಗಿನ್ ಬಗ್ಗೆ ಇಂಗ್ಲಿಷ್ ಅಥವಾ ಕನ್ನಡದಲ್ಲಿ ಕೇಳಬಹುದು."

    # Live DB queries by role
    if role == "student" and any(w in low for w in ("my application", "status", "issued", "how many", "application id", "submitted")):
        counts = context.get("counts", {})
        apps = context.get("applications", [])
        if not apps:
            return "You have not submitted any document applications yet. Open **Apply for Document** (`/student/apply`) to submit your first request."
        lines = [
            f"You have submitted **{counts.get('total', 0)}** application(s) (Pending: {counts.get('pending', 0)}, Issued: {counts.get('issued', 0)}, Rejected: {counts.get('rejected', 0)})."
        ]
        for a in apps[:3]:
            vid_note = f" | Verify ID: `{a['verification_id']}`" if a.get("verification_id") else ""
            lines.append(f"- `{a['application_uid']}` ({a['doc_name']}): **{a['status'].replace('_', ' ').title()}**{vid_note}")
        return "\n".join(lines)

    if role == "hod" and any(w in low for w in ("pending", "how many", "department", "which application", "verify")):
        c = context.get("counts", {})
        dept_name = context.get("department", "your department")
        msg = (
            f"In **{dept_name}**, there are **{c.get('pending_reviews', 0)}** application(s) pending HOD review "
            f"(Total: {c.get('total', 0)}, Recommended: {c.get('recommended', 0)}, Rejected: {c.get('rejected', 0)}, Students: {context.get('dept_students', 0)})."
        )
        items = context.get("pending_items", [])
        if items:
            msg += "\nNext pending: " + ", ".join(f"`{i['application_uid']}` ({i['doc_name']})" for i in items[:3])
        return msg

    if role == "principal" and any(w in low for w in ("waiting", "pending", "how many", "approval", "received")):
        c = context.get("counts", {})
        return (
            f"Currently **{c.get('awaiting_approval', 0)}** application(s) are waiting for your final Principal approval "
            f"(Total received: {c.get('total_received', 0)}, Approved: {c.get('approved', 0)}, Returned: {c.get('returned', 0)}, Rejected: {c.get('rejected', 0)})."
        )

    if role == "admin" and any(w in low for w in ("how many", "registered", "students", "pending", "issued", "certificates", "total")):
        s = context.get("stats", {})
        return (
            f"**Live Portal Statistics:**\n"
            f"- Registered Students: **{s.get('total_students', 0)}** across **{s.get('total_departments', 0)}** courses\n"
            f"- Total Applications: **{s.get('total_applications', 0)}** (Pending: **{s.get('pending_applications', 0)}**, Ready for Admin: **{s.get('principal_approved_ready', 0)}**)\n"
            f"- Issued Certificates: **{s.get('issued_documents', 0)}**"
        )

    # Follow-up resolution using previous conversation turn
    if history and any(w in low for w in ("what if", "and then", "how do i do that", "what about", "next step")):
        prev_text = " ".join(h["content"] for h in history[-2:]).lower()
        if "reject" in low:
            return "Open the application details page to view the rejection remarks and follow the instructions provided by the reviewing authority."
        if "application" in prev_text or "track" in prev_text:
            return "Once submitted, your application moves from **HOD Verification** → **Principal Approval** → **Issued PDF**, which you can download in **My Documents**."

    faq_ans = _fuzzy_faq_match(message)
    if faq_ans:
        return faq_ans

    return (
        "I am the **GECM Smart Assistant**. I can help with student registration, applying for Bonafide/Study/TC/Marks Card, "
        "checking your live application status, HOD/Principal/Admin workflows, and QR/PDF verification. "
        "Could you rephrase your question or pick one of the suggested questions below?"
    )


def _sanitize_context_for_ai(context):
    """Strip unnecessary student PII before sending context to external AI."""
    role = context.get("role", "public")
    if role == "student":
        stu = context.get("student") or {}
        return {
            "role": "student",
            "department": stu.get("department"),
            "semester": stu.get("semester"),
            "counts": context.get("counts", {}),
            "applications": [
                {
                    "application_uid": a.get("application_uid"),
                    "doc_name": a.get("doc_name"),
                    "status": a.get("status"),
                }
                for a in context.get("applications", [])
            ],
        }
    if role == "hod":
        return {
            "role": "hod",
            "department": context.get("department"),
            "dept_students": context.get("dept_students", 0),
            "counts": context.get("counts", {}),
            "pending_items": [
                {
                    "application_uid": i.get("application_uid"),
                    "doc_name": i.get("doc_name"),
                }
                for i in context.get("pending_items", [])
            ],
        }
    return context


def _list_available_gemini_models(client):
    """Return a short list of available Gemini model names for diagnostics."""
    try:
        models = []
        for m in client.models.list():
            name = getattr(m, "name", "") or ""
            if "gemini" in name.lower():
                models.append(name.replace("models/", ""))
            if len(models) >= 8:
                break
        return models
    except Exception:
        return []


def _call_gemini_llm(message, context, history):
    if (Config.AI_PROVIDER or "google").lower() != "google" or not Config.GEMINI_API_KEY:
        return None, "no_api_key"

    sanitized_context = _sanitize_context_for_ai(context)
    system_prompt = (
        "You are GECM Smart Assistant for Government Engineering College, Mosalehosahalli (GECM). "
        "Be concise, accurate, and step-by-step. Never invent application statuses or student data. "
        "Never claim you can approve/reject applications or modify database records. "
        "Support English and Kannada queries. If you do not know something, say so clearly.\n\n"
        f"VERIFIED PORTAL KNOWLEDGE:\n{GECM_KNOWLEDGE_SUMMARY}\n\n"
        f"AUTHORIZED ANONYMIZED USER CONTEXT (JSON):\n{json.dumps(sanitized_context, default=str)}"
    )

    contents = []
    for h in history[-6:]:
        h_role = "model" if h.get("role") == "assistant" else "user"
        contents.append(
            types.Content(
                role=h_role,
                parts=[types.Part.from_text(text=h.get("content", ""))],
            )
        )
    contents.append(
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=message)],
        )
    )

    try:
        timeout_ms = max(1000, int(Config.AI_TIMEOUT_SECONDS) * 1000)
        client = genai.Client(
            api_key=Config.GEMINI_API_KEY,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        response = client.models.generate_content(
            model=Config.GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.2,
                max_output_tokens=350,
            ),
        )
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            return None, "provider_error"
        return text, "gemini_connected"
    except Exception as exc:
        err_str = str(exc).lower()
        if "429" in err_str or "resource_exhausted" in err_str or "quota" in err_str:
            log_app_error("gemini_quota_exhausted", exc)
            return None, "quota_exhausted"
        if "404" in err_str or "not_found" in err_str or "not found" in err_str or "not supported" in err_str:
            available = _list_available_gemini_models(client) if "client" in locals() else []
            log_app_error(
                "gemini_model_unavailable",
                RuntimeError(f"Model '{Config.GEMINI_MODEL}' unavailable. Available: {available}"),
            )
            return None, "model_unavailable"
        log_app_error("gemini_provider_call", exc)
        return None, "provider_error"


def generate_assistant_reply(message, session_data, history):
    cleaned = (message or "").strip()
    if not cleaned:
        return {"ok": False, "error": "Please enter a question before sending."}, 400
    if len(cleaned) > 1000:
        return {"ok": False, "error": "Message is too long (maximum 1000 characters)."}, 400

    role = session_data.get("role") or "public"
    blocked, block_msg = _is_prompt_injection_or_unauthorized_action(cleaned, role)
    if blocked:
        log_security_event("assistant_guardrail_triggered", f"role={role}")
        return {
            "ok": True,
            "reply": block_msg,
            "provider_mode": "guardrail",
            "role": role,
            "suggested_questions": ROLE_SUGGESTED_QUESTIONS.get(role, ROLE_SUGGESTED_QUESTIONS["public"]),
        }, 200

    live_context = get_role_live_context(session_data)

    # Try Google Gemini free tier if configured, else graceful KB + live DB fallback
    llm_reply, mode = _call_gemini_llm(cleaned, live_context, history)
    if llm_reply:
        reply_text = llm_reply
        provider_mode = mode
    else:
        reply_text = _answer_from_live_context(cleaned, live_context, history)
        if mode == "no_api_key":
            provider_mode = "faq_fallback"
        elif mode == "quota_exhausted":
            provider_mode = "faq_fallback_quota_exhausted"
        elif mode == "model_unavailable":
            provider_mode = "faq_fallback_model_unavailable"
        else:
            provider_mode = "faq_fallback_on_error"

    return {
        "ok": True,
        "reply": reply_text,
        "provider_mode": provider_mode,
        "role": role,
        "suggested_questions": ROLE_SUGGESTED_QUESTIONS.get(role, ROLE_SUGGESTED_QUESTIONS["public"]),
    }, 200
