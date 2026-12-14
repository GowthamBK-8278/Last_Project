import hmac
import re
import secrets
import time
from collections import defaultdict, deque
from functools import wraps
from threading import Lock

from flask import jsonify, request, session

from database.db import get_db

EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# In-memory sliding window rate limiter for login attempts
_LOGIN_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
_RATE_LIMIT_LOCK = Lock()
MAX_LOGIN_ATTEMPTS = 8
LOGIN_WINDOW_SECONDS = 300


def is_valid_email(email: str) -> bool:
    """Validate email syntax."""
    return bool(email and EMAIL_PATTERN.match(email))


def get_csrf_token() -> str:
    """Return the current session CSRF token, creating one if absent."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def validate_csrf_request() -> bool:
    """Verify the request's CSRF token against the session token."""
    expected = session.get("_csrf_token")
    provided = request.headers.get("X-CSRF-Token", "")
    if not provided and request.is_json:
        payload = request.get_json(silent=True) or {}
        if isinstance(payload, dict):
            provided = str(payload.get("csrf_token") or "")
    if not expected or not provided:
        return False
    return hmac.compare_digest(str(expected), str(provided))


def _rate_limit_key(email: str) -> str:
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "local")
    ip = ip.split(",")[0].strip()
    return f"{ip}:{email}"


def is_login_rate_limited(email: str) -> bool:
    """Return True if too many failed login attempts occurred in the window."""
    key = _rate_limit_key(email)
    now = time.monotonic()
    with _RATE_LIMIT_LOCK:
        attempts = _LOGIN_ATTEMPTS[key]
        while attempts and now - attempts[0] > LOGIN_WINDOW_SECONDS:
            attempts.popleft()
        return len(attempts) >= MAX_LOGIN_ATTEMPTS


def record_failed_login(email: str) -> None:
    """Record a failed login attempt for rate limiting."""
    key = _rate_limit_key(email)
    now = time.monotonic()
    with _RATE_LIMIT_LOCK:
        attempts = _LOGIN_ATTEMPTS[key]
        while attempts and now - attempts[0] > LOGIN_WINDOW_SECONDS:
            attempts.popleft()
        attempts.append(now)


def clear_failed_logins(email: str) -> None:
    """Clear tracked failed login attempts after a successful login."""
    key = _rate_limit_key(email)
    with _RATE_LIMIT_LOCK:
        _LOGIN_ATTEMPTS.pop(key, None)


def reset_all_rate_limits() -> None:
    """Reset all rate-limit counters (intended for isolated test suites)."""
    with _RATE_LIMIT_LOCK:
        _LOGIN_ATTEMPTS.clear()


def get_authenticated_user():
    """Fetch the active user for the current session, or None if invalid/inactive."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    connection = get_db()
    try:
        user = connection.execute(
            """
            SELECT id, name, email, role, is_active, created_at
            FROM users
            WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
    finally:
        connection.close()

    if user is None or not user["is_active"]:
        session.clear()
        return None
    return dict(user)


def login_required(fn):
    """Decorator enforcing an active authenticated session."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_authenticated_user()
        if user is None:
            return jsonify({
                "success": False,
                "message": "Authentication required."
            }), 401
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    """Decorator enforcing an active authenticated administrator session."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_authenticated_user()
        if user is None:
            return jsonify({
                "success": False,
                "message": "Authentication required."
            }), 401
        if user["role"] != "admin":
            return jsonify({
                "success": False,
                "message": "Admin access required."
            }), 403
        return fn(*args, **kwargs)
    return wrapper
