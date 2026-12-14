from flask import Blueprint, jsonify, request

from backend.services.security import admin_required, is_valid_email, login_required
from database.db import get_db

college = Blueprint("college", __name__, url_prefix="/api/college")

RESOURCES = {
    "departments": {
        "fields": ["name", "hod_name", "description"],
        "required": ["name"],
    },
    "courses": {
        "fields": ["name", "department_id", "duration", "degree_type", "description"],
        "required": ["name"],
    },
    "faculty": {
        "fields": ["name", "email", "designation", "department_id", "qualification"],
        "required": ["name"],
    },
    "fees": {
        "fields": ["course_id", "academic_year", "tuition_fee", "other_fee"],
        "required": ["tuition_fee"],
    },
    "exams": {
        "fields": ["course_id", "subject", "exam_date", "exam_time", "semester"],
        "required": ["subject", "exam_date"],
    },
    "events": {
        "fields": ["title", "description", "event_date", "location"],
        "required": ["title", "event_date"],
    },
}


def _clean_resource_payload(resource: str, data: dict, partial: bool = False):
    """Validate and normalize fields for a college resource."""
    config = RESOURCES[resource]
    values = {}

    for key in config["fields"]:
        if key not in data:
            continue
        raw = data[key]
        if isinstance(raw, str):
            raw = raw.strip()
        if key in ("department_id", "course_id", "semester"):
            if raw == "" or raw is None:
                values[key] = None
            else:
                try:
                    num = int(raw)
                except (TypeError, ValueError):
                    return None, f"Invalid numeric value for {key}."
                if key == "semester" and not (1 <= num <= 12):
                    return None, "Semester must be between 1 and 12."
                values[key] = num
        elif key in ("tuition_fee", "other_fee"):
            if raw == "" or raw is None:
                values[key] = 0.0 if key == "other_fee" else None
            else:
                try:
                    amount = float(raw)
                except (TypeError, ValueError):
                    return None, f"Invalid amount for {key}."
                if amount < 0:
                    return None, f"{key.replace('_', ' ').title()} cannot be negative."
                values[key] = round(amount, 2)
        else:
            values[key] = raw if raw != "" else None

    if not partial:
        for req in config["required"]:
            if req not in values or values[req] is None or values[req] == "":
                return None, f"{req.replace('_', ' ').title()} is required."
    else:
        if not values:
            return None, "No valid fields provided."
        for req in config["required"]:
            if req in values and (values[req] is None or values[req] == ""):
                return None, f"{req.replace('_', ' ').title()} cannot be empty."

    if resource == "faculty" and values.get("email"):
        if not is_valid_email(str(values["email"])):
            return None, "Enter a valid faculty email address."

    return values, None


def _verify_foreign_keys(connection, resource: str, values: dict) -> str | None:
    if values.get("department_id") is not None:
        dept = connection.execute(
            "SELECT id FROM departments WHERE id = ?",
            (values["department_id"],),
        ).fetchone()
        if dept is None:
            return "Selected department does not exist."

    if values.get("course_id") is not None:
        course = connection.execute(
            "SELECT id FROM courses WHERE id = ?",
            (values["course_id"],),
        ).fetchone()
        if course is None:
            return "Selected course does not exist."

    return None


@college.route("/profile", methods=["GET"])
@login_required
def get_profile():
    """Return the college profile record."""
    connection = get_db()
    try:
        profile = connection.execute(
            "SELECT * FROM college_info WHERE id = 1"
        ).fetchone()
        return jsonify({
            "success": True,
            "profile": dict(profile) if profile else None,
        })
    finally:
        connection.close()


@college.route("/profile", methods=["PUT"])
@admin_required
def update_profile():
    """Create or update the college profile (admin only)."""
    data = request.get_json(silent=True) or {}
    allowed = [
        "college_name",
        "address",
        "email",
        "phone",
        "website",
        "description",
    ]
    values = {}
    for key in allowed:
        if key in data:
            val = data[key]
            values[key] = val.strip() if isinstance(val, str) else val

    if not values:
        return jsonify({
            "success": False,
            "message": "No valid fields provided."
        }), 400

    if "college_name" in values and not str(values["college_name"] or "").strip():
        return jsonify({
            "success": False,
            "message": "College name cannot be empty."
        }), 400

    if values.get("email") and not is_valid_email(str(values["email"])):
        return jsonify({
            "success": False,
            "message": "Enter a valid college email address."
        }), 400

    if values.get("website"):
        site = str(values["website"]).strip()
        if not (site.startswith("http://") or site.startswith("https://")):
            return jsonify({
                "success": False,
                "message": "Website URL must start with http:// or https://."
            }), 400

    connection = get_db()
    try:
        existing = connection.execute(
            "SELECT id FROM college_info WHERE id = 1"
        ).fetchone()
        if existing is None and "college_name" not in values:
            return jsonify({
                "success": False,
                "message": "College name is required."
            }), 400

        connection.execute("""
            INSERT OR IGNORE INTO college_info (id, college_name)
            VALUES (1, 'EduBot College')
        """)

        assignments = ", ".join(f"{key} = ?" for key in values)
        connection.execute(
            f"UPDATE college_info SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE id = 1",
            list(values.values()),
        )
        connection.commit()

        updated = connection.execute(
            "SELECT * FROM college_info WHERE id = 1"
        ).fetchone()
        return jsonify({
            "success": True,
            "message": "College profile updated successfully.",
            "profile": dict(updated),
        })
    finally:
        connection.close()


@college.route("/<resource>", methods=["GET"])
@login_required
def get_records(resource: str):
    """Fetch records for a college resource with optional search and filters."""
    if resource not in RESOURCES:
        return jsonify({"success": False, "message": "Invalid resource."}), 404

    q = request.args.get("q", "").strip()
    department_id = request.args.get("department_id", "").strip()
    course_id = request.args.get("course_id", "").strip()
    semester = request.args.get("semester", "").strip()
    date_filter = request.args.get("date", "").strip()

    where_clauses: list[str] = []
    params: list = []

    if resource == "departments":
        sql = "SELECT * FROM departments"
        if q:
            like = f"%{q}%"
            where_clauses.append("(name LIKE ? OR COALESCE(hod_name, '') LIKE ? OR COALESCE(description, '') LIKE ?)")
            params.extend([like, like, like])
        order_by = "ORDER BY name ASC"

    elif resource == "courses":
        sql = """
            SELECT c.*, d.name AS department_name
            FROM courses c
            LEFT JOIN departments d ON c.department_id = d.id
        """
        if q:
            like = f"%{q}%"
            where_clauses.append(
                "(c.name LIKE ? OR COALESCE(c.degree_type, '') LIKE ? OR COALESCE(c.description, '') LIKE ? OR COALESCE(d.name, '') LIKE ?)"
            )
            params.extend([like, like, like, like])
        if department_id:
            where_clauses.append("c.department_id = ?")
            params.append(department_id)
        order_by = "ORDER BY c.id DESC"

    elif resource == "faculty":
        sql = """
            SELECT f.*, d.name AS department_name
            FROM faculty f
            LEFT JOIN departments d ON f.department_id = d.id
        """
        if q:
            like = f"%{q}%"
            where_clauses.append(
                "(f.name LIKE ? OR COALESCE(f.designation, '') LIKE ? OR COALESCE(f.qualification, '') LIKE ? OR COALESCE(f.email, '') LIKE ? OR COALESCE(d.name, '') LIKE ?)"
            )
            params.extend([like, like, like, like, like])
        if department_id:
            where_clauses.append("f.department_id = ?")
            params.append(department_id)
        order_by = "ORDER BY f.id DESC"

    elif resource == "fees":
        sql = """
            SELECT f.*, c.name AS course_name,
                   (COALESCE(f.tuition_fee, 0) + COALESCE(f.other_fee, 0)) AS total_fee
            FROM fees f
            LEFT JOIN courses c ON f.course_id = c.id
        """
        if q:
            like = f"%{q}%"
            where_clauses.append("(COALESCE(c.name, '') LIKE ? OR COALESCE(f.academic_year, '') LIKE ?)")
            params.extend([like, like])
        if course_id:
            where_clauses.append("f.course_id = ?")
            params.append(course_id)
        order_by = "ORDER BY f.id DESC"

    elif resource == "exams":
        sql = """
            SELECT e.*, c.name AS course_name
            FROM exams e
            LEFT JOIN courses c ON e.course_id = c.id
        """
        if q:
            like = f"%{q}%"
            where_clauses.append("(e.subject LIKE ? OR COALESCE(c.name, '') LIKE ?)")
            params.extend([like, like])
        if semester:
            where_clauses.append("e.semester = ?")
            params.append(semester)
        if course_id:
            where_clauses.append("e.course_id = ?")
            params.append(course_id)
        order_by = "ORDER BY e.exam_date ASC, e.id DESC"

    else:  # events
        sql = "SELECT * FROM events"
        if q:
            like = f"%{q}%"
            where_clauses.append("(title LIKE ? OR COALESCE(description, '') LIKE ? OR COALESCE(location, '') LIKE ?)")
            params.extend([like, like, like])
        if date_filter:
            where_clauses.append("event_date = ?")
            params.append(date_filter)
        order_by = "ORDER BY event_date ASC, id DESC"

    if where_clauses:
        sql += " WHERE " + " AND ".join(where_clauses)
    sql += " " + order_by

    connection = get_db()
    try:
        records = connection.execute(sql, params).fetchall()
        return jsonify({
            "success": True,
            "data": [dict(record) for record in records],
        })
    finally:
        connection.close()


@college.route("/<resource>", methods=["POST"])
@admin_required
def add_record(resource: str):
    """Add a new college resource record (admin only)."""
    if resource not in RESOURCES:
        return jsonify({"success": False, "message": "Invalid resource."}), 404

    data = request.get_json(silent=True) or {}
    values, error_msg = _clean_resource_payload(resource, data, partial=False)
    if error_msg:
        return jsonify({"success": False, "message": error_msg}), 400

    connection = get_db()
    try:
        fk_error = _verify_foreign_keys(connection, resource, values)
        if fk_error:
            return jsonify({"success": False, "message": fk_error}), 400

        columns = ", ".join(values.keys())
        placeholders = ", ".join(["?"] * len(values))
        cursor = connection.execute(
            f"INSERT INTO {resource} ({columns}) VALUES ({placeholders})",
            list(values.values()),
        )
        connection.commit()

        return jsonify({
            "success": True,
            "message": "Record added successfully.",
            "id": cursor.lastrowid,
        }), 201

    except Exception as error:
        connection.rollback()
        if "UNIQUE constraint failed" in str(error):
            return jsonify({
                "success": False,
                "message": "A record with this name already exists.",
            }), 409
        return jsonify({
            "success": False,
            "message": "Unable to add record. Check the submitted information.",
        }), 400

    finally:
        connection.close()


@college.route("/<resource>/<int:record_id>", methods=["PUT"])
@admin_required
def update_record(resource: str, record_id: int):
    """Update an existing college resource record (admin only)."""
    if resource not in RESOURCES:
        return jsonify({"success": False, "message": "Invalid resource."}), 404

    data = request.get_json(silent=True) or {}
    values, error_msg = _clean_resource_payload(resource, data, partial=True)
    if error_msg:
        return jsonify({"success": False, "message": error_msg}), 400

    connection = get_db()
    try:
        fk_error = _verify_foreign_keys(connection, resource, values)
        if fk_error:
            return jsonify({"success": False, "message": fk_error}), 400

        assignments = ", ".join(f"{key} = ?" for key in values)
        cursor = connection.execute(
            f"UPDATE {resource} SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            list(values.values()) + [record_id],
        )
        connection.commit()

        if cursor.rowcount == 0:
            return jsonify({"success": False, "message": "Record not found."}), 404

        return jsonify({
            "success": True,
            "message": "Record updated successfully.",
        })

    except Exception as error:
        connection.rollback()
        if "UNIQUE constraint failed" in str(error):
            return jsonify({
                "success": False,
                "message": "A record with this name already exists.",
            }), 409
        return jsonify({
            "success": False,
            "message": "Unable to update record.",
        }), 400

    finally:
        connection.close()


@college.route("/<resource>/<int:record_id>", methods=["DELETE"])
@admin_required
def delete_record(resource: str, record_id: int):
    """Delete a college resource record (admin only)."""
    if resource not in RESOURCES:
        return jsonify({"success": False, "message": "Invalid resource."}), 404

    connection = get_db()
    try:
        cursor = connection.execute(
            f"DELETE FROM {resource} WHERE id = ?",
            (record_id,),
        )
        connection.commit()
        if cursor.rowcount == 0:
            return jsonify({"success": False, "message": "Record not found."}), 404

        return jsonify({
            "success": True,
            "message": "Record deleted successfully.",
        })
    finally:
        connection.close()
