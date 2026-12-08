import os
import time
import mysql.connector
from flask import Flask, render_template, request, session, send_file, abort, redirect, url_for, flash
from config import Config
from database.db_connection import query_one
from routes.public_routes import public_bp
from routes.auth_routes import auth_bp
from routes.student_routes import student_bp
from routes.hod_routes import hod_bp
from routes.principal_routes import principal_bp
from routes.admin_routes import admin_bp
from routes.assistant_routes import assistant_bp
from services.logger import log_app_error, get_logger
from services.notification_service import get_user_notifications, get_unread_count
from services.security import generate_csrf_token, validate_csrf, safe_resolve_path


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)
    os.makedirs(Config.GENERATED_DOCUMENTS_FOLDER, exist_ok=True)
    os.makedirs(Config.BACKUP_FOLDER, exist_ok=True)
    os.makedirs(Config.LOG_FOLDER, exist_ok=True)
    get_logger()

    try:
        from database.migrate import run_migrations
        run_migrations()
    except Exception as exc:
        log_app_error("startup_migration", exc)

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(hod_bp)
    app.register_blueprint(principal_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(assistant_bp)

    @app.before_request
    def enforce_security_policies():
        if Config.FORCE_HTTPS and request.headers.get("X-Forwarded-Proto", request.scheme) != "https":
            return redirect(request.url.replace("http://", "https://", 1), code=301)

        validate_csrf()

        if request.endpoint == "static":
            return

        if "user_id" in session:
            now = int(time.time())
            last_act = session.get("last_activity_ts")
            idle_limit = max(60, int(Config.IDLE_TIMEOUT_MINUTES) * 60)
            if last_act and (now - int(last_act)) > idle_limit:
                session.clear()
                flash("Your session expired due to inactivity. Please log in again.", "warning")
                return redirect(url_for("auth.login_selector"))
            session["last_activity_ts"] = now

            try:
                user_row = query_one(
                    "SELECT is_active, deleted_at, session_version FROM users WHERE id = %s",
                    (session["user_id"],),
                )
                sess_ver = session.get("session_version", 1)
                if (
                    not user_row
                    or not user_row["is_active"]
                    or user_row.get("deleted_at") is not None
                    or int(user_row.get("session_version") or 1) != int(sess_ver)
                ):
                    session.clear()
                    flash("Your session is no longer valid. Please log in again.", "warning")
                    return redirect(url_for("auth.login_selector"))
            except Exception:
                pass

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://fonts.googleapis.com; "
            "font-src 'self' https://cdnjs.cloudflare.com https://fonts.gstatic.com data:; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; "
            "frame-ancestors 'self'; "
            "object-src 'self'; "
            "base-uri 'self'; "
            "form-action 'self';",
        )
        if Config.SESSION_COOKIE_SECURE or Config.FORCE_HTTPS:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.context_processor
    def inject_globals():
        user_id = session.get("user_id")
        notifs = []
        unread = 0
        if user_id:
            try:
                notifs = get_user_notifications(user_id, limit=8)
                unread = get_unread_count(user_id)
            except Exception:
                notifs = []
                unread = 0
        client_ip = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.remote_addr
            or "127.0.0.1"
        )
        return {
            "csrf_token": generate_csrf_token,
            "college_name": Config.COLLEGE_NAME,
            "college_code": Config.COLLEGE_CODE,
            "college_address": Config.COLLEGE_ADDRESS,
            "college_phone": Config.COLLEGE_PHONE,
            "college_email": Config.COLLEGE_EMAIL,
            "college_hours": Config.COLLEGE_HOURS,
            "nav_notifications": notifs,
            "unread_notifications_count": unread,
            "session_ip": client_ip,
        }

    @app.template_filter("status_badge")
    def status_badge(status):
        mapping = {
            "submitted": ("Submitted", "primary"),
            "hod_approved": ("HOD Recommended", "info"),
            "hod_rejected": ("HOD Rejected", "danger"),
            "returned_for_clarification": ("Returned for Clarification", "warning"),
            "principal_approved": ("Principal First Approved", "info text-dark"),
            "principal_rejected": ("Principal Rejected", "danger"),
            "admin_verified": ("Admin Verified (Pending Principal Final)", "warning text-dark"),
            "principal_digitally_verified": ("Digitally Verified", "success"),
            "issued": ("Document Issued", "success"),
        }
        return mapping.get(status, (status.replace("_", " ").title(), "secondary"))

    @app.template_filter("sla_badge")
    def sla_badge(ts, status=""):
        if status in ("issued", "hod_rejected", "principal_rejected") or not ts:
            return None
        from datetime import datetime
        try:
            dt = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts))
            hours = max(0, int((datetime.now() - dt).total_seconds() // 3600))
            if hours >= 24:
                return ("Pending >24h - Overdue", "danger")
            if hours >= 12:
                return (f"Pending {hours}h", "warning text-dark")
            return (f"Pending {hours}h", "success")
        except Exception:
            return None

    @app.route("/api/admin/analytics")
    def api_admin_analytics_route():
        if "user_id" not in session or session.get("role") not in ("admin", "principal"):
            abort(403)
        from routes.admin_routes import get_institutional_analytics_payload
        from flask import jsonify
        return jsonify(get_institutional_analytics_payload())

    @app.route("/uploads/photos/<path:filename>")
    def serve_photo(filename):
        if "user_id" not in session:
            abort(403)
        photo_dir = os.path.join(Config.UPLOAD_FOLDER, "photos")
        safe_path = safe_resolve_path(photo_dir, filename)
        if not safe_path or not os.path.isfile(safe_path):
            abort(404)
        return send_file(safe_path)

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("errors/error.html", code=400, title="Bad Request", message="The request could not be processed due to invalid input."), 400

    @app.errorhandler(401)
    def unauthorized(e):
        return render_template("errors/error.html", code=401, title="Authentication Required", message="Please log in to access this resource."), 401

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/error.html", code=403, title="Access Denied", message="You do not have permission to access this resource."), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/error.html", code=404, title="Page Not Found", message="The requested page or resource could not be found."), 404

    @app.errorhandler(405)
    def method_not_allowed(e):
        return render_template("errors/error.html", code=405, title="Method Not Allowed", message="This HTTP method is not allowed for the requested endpoint."), 405

    @app.errorhandler(413)
    def file_too_large(e):
        return render_template("errors/error.html", code=413, title="File Too Large", message="Uploaded file exceeds the maximum allowed size of 5 MB."), 413

    @app.errorhandler(429)
    def too_many_requests(e):
        return render_template("errors/error.html", code=429, title="Too Many Requests", message="Too many requests were sent in a short time. Please wait and try again."), 429

    @app.errorhandler(mysql.connector.Error)
    def db_error(e):
        log_app_error("database", e)
        return render_template("errors/error.html", code=500, title="Database Service Unavailable", message="A database error occurred while processing your request. Please try again later."), 500

    @app.errorhandler(500)
    def internal_error(e):
        log_app_error("internal_server_error", e)
        return render_template("errors/error.html", code=500, title="Internal Server Error", message="An unexpected error occurred. Our technical team has been notified via server logs."), 500

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
