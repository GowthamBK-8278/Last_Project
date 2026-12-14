import os
import sys
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.routes.admin import admin
from backend.routes.auth import auth
from backend.routes.chat import chat
from backend.routes.college import college
from backend.services.security import get_authenticated_user, validate_csrf_request
from database.db import get_db, init_db

load_dotenv(BASE_DIR / ".env")


def create_app() -> Flask:
    """Application factory for EduBot."""
    load_dotenv(BASE_DIR / ".env")

    application = Flask(
        __name__,
        static_folder=str(BASE_DIR / "frontend"),
        static_url_path="",
    )
    application.wsgi_app = ProxyFix(application.wsgi_app, x_for=1, x_proto=1, x_host=1)

    secret_key = os.getenv("SECRET_KEY", "").strip()
    if not secret_key:
        raise RuntimeError("SECRET_KEY is missing from .env")

    max_upload_mb = 10
    try:
        max_upload_mb = max(int(os.getenv("MAX_UPLOAD_MB", "10")), 1)
    except ValueError:
        max_upload_mb = 10

    application.config["SECRET_KEY"] = secret_key
    application.config["MAX_CONTENT_LENGTH"] = max_upload_mb * 1024 * 1024
    application.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)
    application.config["SESSION_COOKIE_HTTPONLY"] = True
    application.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    application.config["SESSION_COOKIE_SECURE"] = (
        os.getenv("COOKIE_SECURE", "false").lower() == "true"
    )

    @application.before_request
    def enforce_csrf():
        if (
            request.path.startswith("/api/")
            and request.method in ("POST", "PUT", "PATCH", "DELETE")
        ):
            if not validate_csrf_request():
                return jsonify({
                    "success": False,
                    "message": "Invalid or missing CSRF token. Please refresh the page and try again.",
                }), 403

    application.register_blueprint(auth)
    application.register_blueprint(college)
    application.register_blueprint(admin)
    application.register_blueprint(chat)

    @application.route("/health", methods=["GET"])
    @application.route("/api/health", methods=["GET"])
    def health():
        connection = get_db()
        try:
            connection.execute("SELECT 1").fetchone()
            return jsonify({"success": True, "status": "ok", "database": "connected"})
        except Exception:
            return jsonify({"success": False, "status": "error"}), 503
        finally:
            connection.close()

    @application.route("/")
    def home():
        return send_from_directory(application.static_folder, "index.html")

    @application.route("/login")
    def login_page():
        return send_from_directory(application.static_folder, "login.html")

    @application.route("/register")
    def register_page():
        return send_from_directory(application.static_folder, "register.html")

    @application.route("/admin")
    def admin_dashboard():
        user = get_authenticated_user()
        if user is None:
            return redirect("/login")
        if user["role"] != "admin":
            return redirect("/")
        return send_from_directory(application.static_folder, "admin.html")

    @application.errorhandler(404)
    def handle_not_found(err):
        if request.path.startswith("/api/"):
            return jsonify({"success": False, "message": "Resource not found."}), 404
        return send_from_directory(application.static_folder, "index.html")

    @application.errorhandler(413)
    def handle_file_too_large(err):
        return jsonify({
            "success": False,
            "message": f"Uploaded file exceeds the {max_upload_mb} MB limit.",
        }), 413

    @application.errorhandler(500)
    def handle_server_error(err):
        if request.path.startswith("/api/"):
            return jsonify({
                "success": False,
                "message": "An unexpected server error occurred. Please try again.",
            }), 500
        return "Internal Server Error", 500

    init_db()
    return application


app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "false").lower() == "true",
    )
