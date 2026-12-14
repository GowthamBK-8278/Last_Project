from flask import Blueprint, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from backend.services.security import (
    clear_failed_logins,
    get_authenticated_user,
    get_csrf_token,
    is_login_rate_limited,
    is_valid_email,
    login_required,
    record_failed_login,
)
from database.db import get_db

auth = Blueprint("auth", __name__, url_prefix="/api")


@auth.route("/csrf-token", methods=["GET"])
def csrf_token():
    """Issue a session-bound CSRF token for state-changing API requests."""
    return jsonify({
        "success": True,
        "csrf_token": get_csrf_token()
    })


@auth.route("/register", methods=["POST"])
def register():
    """Register a new student account (public registration never creates admins)."""
    data = request.get_json(silent=True) or {}

    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    if not name or not email or not password:
        return jsonify({
            "success": False,
            "message": "All fields are required."
        }), 400

    if len(name) > 100:
        return jsonify({
            "success": False,
            "message": "Name must be 100 characters or fewer."
        }), 400

    if not is_valid_email(email):
        return jsonify({
            "success": False,
            "message": "Enter a valid email address."
        }), 400

    if len(password) < 8:
        return jsonify({
            "success": False,
            "message": "Password must contain at least 8 characters."
        }), 400

    connection = get_db()
    try:
        hashed_password = generate_password_hash(password)
        connection.execute(
            """
            INSERT INTO users (name, email, password, role, is_active)
            VALUES (?, ?, ?, 'student', 1)
            """,
            (name, email, hashed_password),
        )
        connection.commit()

        return jsonify({
            "success": True,
            "message": "Registration successful!"
        }), 201

    except Exception as error:
        if "UNIQUE constraint failed" in str(error):
            return jsonify({
                "success": False,
                "message": "Email already registered."
            }), 409
        return jsonify({
            "success": False,
            "message": "Registration failed."
        }), 500

    finally:
        connection.close()


@auth.route("/login", methods=["POST"])
def login():
    """Authenticate an active student or administrator and start a session."""
    data = request.get_json(silent=True) or {}

    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    if not email or not password:
        return jsonify({
            "success": False,
            "message": "Email and password are required."
        }), 400

    if is_login_rate_limited(email):
        return jsonify({
            "success": False,
            "message": "Too many failed login attempts. Please wait a few minutes and try again."
        }), 429

    connection = get_db()
    try:
        user = connection.execute(
            "SELECT * FROM users WHERE email = ?",
            (email,),
        ).fetchone()
    finally:
        connection.close()

    if user is None or not check_password_hash(user["password"], password):
        record_failed_login(email)
        return jsonify({
            "success": False,
            "message": "Invalid email or password."
        }), 401

    if not user["is_active"]:
        return jsonify({
            "success": False,
            "message": "Your account has been deactivated. Please contact an administrator."
        }), 403

    clear_failed_logins(email)

    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    new_csrf = get_csrf_token()

    return jsonify({
        "success": True,
        "message": "Login successful!",
        "role": user["role"],
        "name": user["name"],
        "csrf_token": new_csrf,
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "role": user["role"],
        },
    })


@auth.route("/me", methods=["GET"])
def current_user():
    """Return the authenticated user's profile and CSRF token."""
    user = get_authenticated_user()
    if user is None:
        return jsonify({"authenticated": False}), 401

    return jsonify({
        "authenticated": True,
        "csrf_token": get_csrf_token(),
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "role": user["role"],
            "created_at": user["created_at"],
        },
    })


@auth.route("/me", methods=["PUT"])
@login_required
def update_current_user():
    """Allow the signed-in user to update their display name or password."""
    user = get_authenticated_user()
    data = request.get_json(silent=True) or {}

    name = str(data.get("name", user["name"])).strip()
    current_password = str(data.get("current_password", ""))
    new_password = str(data.get("new_password", ""))

    if not name:
        return jsonify({
            "success": False,
            "message": "Name cannot be empty."
        }), 400

    if len(name) > 100:
        return jsonify({
            "success": False,
            "message": "Name must be 100 characters or fewer."
        }), 400

    connection = get_db()
    try:
        if new_password:
            if len(new_password) < 8:
                return jsonify({
                    "success": False,
                    "message": "New password must contain at least 8 characters."
                }), 400

            row = connection.execute(
                "SELECT password FROM users WHERE id = ?",
                (user["id"],),
            ).fetchone()
            if not row or not check_password_hash(row["password"], current_password):
                return jsonify({
                    "success": False,
                    "message": "Current password is incorrect."
                }), 400

            connection.execute(
                """
                UPDATE users
                SET name = ?, password = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (name, generate_password_hash(new_password), user["id"]),
            )
        else:
            connection.execute(
                """
                UPDATE users
                SET name = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (name, user["id"]),
            )
        connection.commit()

        updated = connection.execute(
            "SELECT id, name, email, role, created_at FROM users WHERE id = ?",
            (user["id"],),
        ).fetchone()
        return jsonify({
            "success": True,
            "message": "Profile updated successfully.",
            "user": dict(updated),
        })
    finally:
        connection.close()


@auth.route("/logout", methods=["POST"])
def logout():
    """Clear the active session."""
    session.clear()
    return jsonify({
        "success": True,
        "message": "Logged out successfully."
    })
