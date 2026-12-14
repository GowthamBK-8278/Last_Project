from flask import Blueprint, jsonify, request

from backend.services.document_service import (
    DOCUMENT_CATEGORIES,
    DocumentValidationError,
    DuplicateDocumentError,
    remove_document,
    save_and_index_document,
)
from backend.services.security import admin_required, get_authenticated_user
from database.db import get_db

admin = Blueprint("admin", __name__, url_prefix="/api/admin")


@admin.route("/dashboard-stats", methods=["GET"])
@admin_required
def dashboard_stats():
    """Return overview counts for the admin dashboard."""
    connection = get_db()
    try:
        counts = {
            "departments": connection.execute("SELECT COUNT(*) FROM departments").fetchone()[0],
            "courses": connection.execute("SELECT COUNT(*) FROM courses").fetchone()[0],
            "faculty": connection.execute("SELECT COUNT(*) FROM faculty").fetchone()[0],
            "exams": connection.execute("SELECT COUNT(*) FROM exams").fetchone()[0],
            "events": connection.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "fees": connection.execute("SELECT COUNT(*) FROM fees").fetchone()[0],
            "students": connection.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'student'"
            ).fetchone()[0],
            "active_students": connection.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'student' AND is_active = 1"
            ).fetchone()[0],
            "documents": connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
        }
        return jsonify({"success": True, "stats": counts})
    finally:
        connection.close()


@admin.route("/students", methods=["GET"])
@admin_required
def list_students():
    """List registered student accounts with search and status filtering."""
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip().lower()

    where_clauses = ["role = 'student'"]
    params: list = []

    if q:
        like = f"%{q}%"
        where_clauses.append("(name LIKE ? OR email LIKE ?)")
        params.extend([like, like])

    if status == "active":
        where_clauses.append("is_active = 1")
    elif status == "inactive":
        where_clauses.append("is_active = 0")

    sql = (
        "SELECT id, name, email, role, is_active, created_at, updated_at "
        "FROM users WHERE " + " AND ".join(where_clauses) + " ORDER BY created_at DESC, id DESC"
    )

    connection = get_db()
    try:
        rows = connection.execute(sql, params).fetchall()
        return jsonify({
            "success": True,
            "data": [dict(row) for row in rows],
        })
    finally:
        connection.close()


@admin.route("/students/<int:student_id>", methods=["GET"])
@admin_required
def get_student(student_id: int):
    """Fetch a single student's profile details (without password hash)."""
    connection = get_db()
    try:
        row = connection.execute(
            """
            SELECT id, name, email, role, is_active, created_at, updated_at
            FROM users
            WHERE id = ? AND role = 'student'
            """,
            (student_id,),
        ).fetchone()
        if row is None:
            return jsonify({"success": False, "message": "Student not found."}), 404

        conv_count = connection.execute(
            "SELECT COUNT(*) FROM conversations WHERE user_id = ?",
            (student_id,),
        ).fetchone()[0]

        student = dict(row)
        student["conversation_count"] = conv_count
        return jsonify({"success": True, "student": student})
    finally:
        connection.close()


@admin.route("/students/<int:student_id>/status", methods=["PATCH"])
@admin_required
def update_student_status(student_id: int):
    """Activate or deactivate a student account."""
    data = request.get_json(silent=True) or {}
    if "is_active" not in data or not isinstance(data["is_active"], bool):
        return jsonify({
            "success": False,
            "message": "is_active boolean value is required.",
        }), 400

    new_status = 1 if data["is_active"] else 0
    connection = get_db()
    try:
        cursor = connection.execute(
            """
            UPDATE users
            SET is_active = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND role = 'student'
            """,
            (new_status, student_id),
        )
        connection.commit()

        if cursor.rowcount == 0:
            return jsonify({"success": False, "message": "Student not found."}), 404

        status_label = "activated" if new_status else "deactivated"
        return jsonify({
            "success": True,
            "message": f"Student account {status_label}.",
            "is_active": bool(new_status),
        })
    finally:
        connection.close()


@admin.route("/documents", methods=["GET"])
@admin_required
def list_documents():
    """List uploaded college documents with optional category and search filters."""
    category = request.args.get("category", "").strip()
    q = request.args.get("q", "").strip()

    where_clauses: list[str] = []
    params: list = []

    if category:
        where_clauses.append("d.category = ?")
        params.append(category)

    if q:
        like = f"%{q}%"
        where_clauses.append("(d.title LIKE ? OR d.original_filename LIKE ? OR d.category LIKE ?)")
        params.extend([like, like, like])

    sql = """
        SELECT d.id, d.title, d.original_filename, d.file_type, d.file_size,
               d.category, d.chunk_count, d.created_at, u.name AS uploaded_by_name
        FROM documents d
        LEFT JOIN users u ON d.uploaded_by = u.id
    """
    if where_clauses:
        sql += " WHERE " + " AND ".join(where_clauses)
    sql += " ORDER BY d.created_at DESC, d.id DESC"

    connection = get_db()
    try:
        rows = connection.execute(sql, params).fetchall()
        return jsonify({
            "success": True,
            "categories": DOCUMENT_CATEGORIES,
            "data": [dict(row) for row in rows],
        })
    finally:
        connection.close()


@admin.route("/documents", methods=["POST"])
@admin_required
def upload_document():
    """Upload, extract, chunk, and index a college document into ChromaDB."""
    user = get_authenticated_user()
    file_storage = request.files.get("file")
    category = str(request.form.get("category", "")).strip()
    title = request.form.get("title")

    try:
        doc = save_and_index_document(
            file_storage=file_storage,
            category=category,
            title=title,
            uploaded_by=user["id"],
        )
        return jsonify({
            "success": True,
            "message": "Document uploaded and indexed successfully.",
            "document": doc,
        }), 201
    except DocumentValidationError as err:
        return jsonify({"success": False, "message": str(err)}), 400
    except DuplicateDocumentError as err:
        return jsonify({"success": False, "message": str(err)}), 409
    except Exception:
        return jsonify({
            "success": False,
            "message": "Unable to process and index the uploaded document.",
        }), 500


@admin.route("/documents/<int:doc_id>", methods=["DELETE"])
@admin_required
def delete_document(doc_id: int):
    """Delete a document along with its stored file and ChromaDB vectors."""
    try:
        deleted = remove_document(doc_id)
        if not deleted:
            return jsonify({"success": False, "message": "Document not found."}), 404
        return jsonify({
            "success": True,
            "message": "Document deleted successfully.",
        })
    except Exception:
        return jsonify({
            "success": False,
            "message": "Failed to delete document.",
        }), 500
