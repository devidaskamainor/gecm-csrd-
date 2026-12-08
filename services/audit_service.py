from flask import request, has_request_context
from database.db_connection import execute_write, query_all
from services.logger import log_app_error


def record_audit_log(actor_id, actor_role, action_type, target_application_id=None, details=""):
    ip_addr = "system"
    if has_request_context():
        ip_addr = request.headers.get("X-Forwarded-For", request.remote_addr or "127.0.0.1").split(",")[0].strip()
    try:
        execute_write(
            """
            INSERT INTO audit_logs (actor_id, actor_role, action_type, target_application_id, ip_address, details)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (actor_id, actor_role or "public", action_type, target_application_id, ip_addr, details),
        )
    except Exception as exc:
        log_app_error("record_audit_log", exc)


def list_audit_logs(search="", role="", limit=200):
    sql = """
        SELECT al.*, u.username AS actor_username, u.full_name AS actor_name, da.application_uid
        FROM audit_logs al
        LEFT JOIN users u ON u.id = al.actor_id
        LEFT JOIN document_applications da ON da.id = al.target_application_id
        WHERE 1=1
    """
    params = []
    if role:
        sql += " AND al.actor_role = %s"
        params.append(role)
    if search:
        sql += " AND (al.action_type LIKE %s OR al.details LIKE %s OR u.username LIKE %s OR da.application_uid LIKE %s)"
        like = f"%{search}%"
        params.extend([like, like, like, like])
    sql += " ORDER BY al.created_at DESC, al.id DESC LIMIT %s"
    params.append(limit)
    return query_all(sql, tuple(params))
