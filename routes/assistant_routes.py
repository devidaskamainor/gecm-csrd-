"""
Routes for GECM Smart Assistant.
Provides role-aware chat, history, clear, and feedback endpoints.
"""

from flask import Blueprint, jsonify, request, session

from config import Config

from services.assistant_service import (
    ROLE_SUGGESTED_QUESTIONS,
    generate_assistant_reply,
)
from services.logger import get_logger
from services.rate_limiter import rate_limit

assistant_bp = Blueprint("assistant", __name__)
logger = get_logger()

MAX_SESSION_HISTORY = 8


@assistant_bp.route("/api/assistant/chat", methods=["POST"])
@rate_limit(scope="ai_assistant", max_requests=Config.AI_RATE_LIMIT_MAX, window_seconds=Config.AI_RATE_LIMIT_WINDOW)
def assistant_chat():
    payload = request.get_json(silent=True) or {}
    if not payload and request.form:
        payload = request.form.to_dict()

    message = (payload.get("message") or "").strip()
    history = session.get("ai_chat_history") or []
    if not isinstance(history, list):
        history = []

    result, status_code = generate_assistant_reply(
        message=message,
        session_data=dict(session),
        history=history,
    )

    if status_code == 200 and result.get("reply"):
        updated_history = list(history) + [
            {"role": "user", "content": message},
            {"role": "assistant", "content": result["reply"]},
        ]
        session["ai_chat_history"] = updated_history[-MAX_SESSION_HISTORY:]
        session.modified = True

    return jsonify(result), status_code


@assistant_bp.route("/api/assistant/history", methods=["GET"])
def assistant_history():
    role = (session.get("role") or "public").lower()
    if role not in ROLE_SUGGESTED_QUESTIONS:
        role = "public"
    history = session.get("ai_chat_history") or []
    if not isinstance(history, list):
        history = []
    return jsonify({
        "role": role,
        "history": history[-MAX_SESSION_HISTORY:],
        "suggested_questions": ROLE_SUGGESTED_QUESTIONS.get(role, ROLE_SUGGESTED_QUESTIONS["public"]),
    })


@assistant_bp.route("/api/assistant/clear", methods=["POST"])
def assistant_clear():
    session["ai_chat_history"] = []
    session.modified = True
    return jsonify({"ok": True})


@assistant_bp.route("/api/assistant/feedback", methods=["POST"])
def assistant_feedback():
    payload = request.get_json(silent=True) or {}
    rating = (payload.get("rating") or "").strip().lower()
    if rating not in {"helpful", "not_helpful"}:
        return jsonify({"error": "Invalid feedback rating."}), 400

    snippet = (payload.get("message_snippet") or "")[:120]
    role = (session.get("role") or "public").lower()
    logger.info(
        "Assistant feedback received",
        extra={
            "extra_data": {
                "role": role,
                "rating": rating,
                "snippet": snippet,
            }
        },
    )
    return jsonify({"ok": True})
