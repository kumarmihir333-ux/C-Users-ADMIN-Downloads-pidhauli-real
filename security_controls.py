from __future__ import annotations

import hmac
import os
import time
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import current_app, jsonify, request


DAILY_GEMINI_LIMIT = max(1, int(os.getenv("MAX_DAILY_GEMINI_CALLS", "250")))
DAILY_QUOTA_MESSAGE = "Daily AI assistant quota reached. Please check live cached mandi prices or try again tomorrow."


def admin_auth_required() -> bool:
    return os.getenv("ADMIN_AUTH_REQUIRED", "false").strip().casefold() in {
        "1", "true", "yes", "on",
    }


def require_admin(view):
    """Optionally require a constant-time checked X-Admin-Key."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not admin_auth_required():
            return view(*args, **kwargs)
        expected = os.getenv("ADMIN_API_KEY", "").strip()
        supplied = request.headers.get("X-Admin-Key", "")
        if len(expected) < 32 or expected.startswith("replace-"):
            return jsonify({"error": "Admin API is not configured. Set a strong ADMIN_API_KEY."}), 503
        if not supplied or not hmac.compare_digest(supplied, expected):
            return jsonify({"error": "A valid X-Admin-Key is required."}), 401
        return view(*args, **kwargs)
    return wrapped


def reserve_gemini_call() -> tuple[bool, int]:
    """Atomically reserve one daily Gemini request in the site's SQLite database."""
    from app import get_db_connection

    now = datetime.now(timezone.utc)
    day_key = now.date().isoformat()
    retry_after = max(1, int((datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc) - now).total_seconds()))
    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT OR IGNORE INTO gemini_usage (usage_date, request_count) VALUES (?, 0)",
            (day_key,),
        )
        current = conn.execute(
            "SELECT request_count FROM gemini_usage WHERE usage_date = ?", (day_key,)
        ).fetchone()[0]
        if current >= DAILY_GEMINI_LIMIT:
            conn.rollback()
            return False, retry_after
        conn.execute(
            "UPDATE gemini_usage SET request_count = request_count + 1, updated_at = CURRENT_TIMESTAMP WHERE usage_date = ?",
            (day_key,),
        )
        conn.commit()
        return True, retry_after
    finally:
        conn.close()


def gemini_quota_response(retry_after: int):
    response = jsonify({"error": DAILY_QUOTA_MESSAGE, "code": "daily_gemini_quota_reached"})
    response.status_code = 429
    response.headers["Retry-After"] = str(max(1, int(retry_after)))
    return response

