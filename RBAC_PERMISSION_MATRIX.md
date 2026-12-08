# RBAC Permission Matrix — GECM Portal

All authorization checks are enforced **server-side** in Flask route decorators (`@role_required`, `@permission_required`) and service-layer ownership checks (`services/security.py`). Access is **denied by default**.

## Role Definitions & Permissions

| Permission Key | Student | HOD | Principal | Admin Staff |
|---|:---:|:---:|:---:|:---:|
| `profile:view_own` | Yes | - | - | - |
| `profile:edit_own` | Yes | - | - | - |
| `application:submit` | Yes | - | - | - |
| `application:view_own` | Yes (Own USN only) | - | - | - |
| `application:track_own` | Yes (Own USN only) | - | - | - |
| `certificate:download_own` | Yes (Issued & Own only) | - | - | - |
| `account:manage_own` | Yes | Yes | Yes | Yes |
| `department:view_assigned` | - | Yes (Assigned Dept only) | - | - |
| `application:review_department` | - | Yes (Assigned Dept only) | - | - |
| `application:approve_hod` | - | Yes (Assigned Dept only) | - | - |
| `application:reject_hod` | - | Yes (Assigned Dept only) | - | - |
| `application:forward_principal` | - | Yes (Assigned Dept only) | - | - |
| `institution:view_hod_approved` | - | - | Yes | - |
| `application:approve_principal` | - | - | Yes | - |
| `application:reject_principal` | - | - | Yes | - |
| `application:return_clarification` | - | - | Yes | - |
| `application:forward_admin` | - | - | Yes | - |
| `student:manage` | - | - | - | Yes |
| `department:manage` | - | - | - | Yes |
| `application:process_approved` | - | - | - | Yes |
| `certificate:generate` | - | - | - | Yes |
| `certificate:issue` | - | - | - | Yes |
| `certificate:revoke` | - | - | Yes | Yes |
| `analytics:view` | - | - | Yes | Yes |
| `backup:manage` | - | - | - | Yes |
| `audit:view` | - | - | - | Yes |

## Row-Level & Workflow Isolation Rules
- **Students:** Every student query filters by `student_id` derived from `session["user_id"]`. Students cannot approve/reject applications or view another USN's records.
- **HODs:** Every HOD query filters by `department_id = session["department_id"]`.
- **Principal:** Reviews only HOD-recommended applications (`hod_approved`) and cannot issue PDFs directly.
- **Admin Staff:** Processes only `principal_approved` applications for PDF generation/issuance; cannot bypass HOD or Principal stages.
- **Role Immutability:** `role` is never accepted from registration or profile forms.
