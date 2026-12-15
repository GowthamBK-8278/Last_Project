import io
import json
import sys
from pathlib import Path

from werkzeug.datastructures import FileStorage

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.services.document_service import (
    DuplicateDocumentError,
    remove_document,
    save_and_index_document,
)
from database.db import get_db, init_db

DEFAULT_JSON_PATH = BASE_DIR / "datasets" / "college_dataset.json"


def load_college_json(json_path: Path = DEFAULT_JSON_PATH) -> dict:
    """Load the structured college JSON dataset into SQLite tables and ChromaDB RAG."""
    if not json_path.exists():
        raise FileNotFoundError(f"Dataset file not found: {json_path}")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    init_db()

    conn = get_db()
    stats = {}

    try:
        admin_row = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' ORDER BY id ASC LIMIT 1"
        ).fetchone()
        admin_id = admin_row["id"] if admin_row else None

        # Remove previously seeded placeholder documents or older college_dataset.json
        old_docs = conn.execute(
            """
            SELECT id FROM documents
            WHERE original_filename IN ('Admissions_Procedure_2026.txt', ?)
            """,
            (json_path.name,),
        ).fetchall()
    finally:
        conn.close()

    for doc in old_docs:
        remove_document(doc["id"])

    conn = get_db()
    try:
        # Clear only college content tables (never touch users, conversations, or messages)
        for table in ("exams", "fees", "faculty", "courses", "events", "departments", "college_info"):
            conn.execute(f"DELETE FROM {table}")

        # 1. College Profile (derived from admission_information contacts & levels)
        admissions = data.get("admission_information", [])
        ug = next((a for a in admissions if "UG" in str(a.get("admission_id", ""))), None)
        pg = next((a for a in admissions if "PG" in str(a.get("admission_id", ""))), None)
        primary_adm = ug or (admissions[0] if admissions else {})
        desc_parts = []
        if ug:
            desc_parts.append(
                f"UG Admissions ({ug['admission_id']}): {ug['eligibility']} | Selection: {ug['selection_process']} | Dates: {ug['application_start_date']} to {ug['application_end_date']}"
            )
        if pg:
            desc_parts.append(
                f"PG Admissions ({pg['admission_id']}): {pg['eligibility']} | Selection: {pg['selection_process']} | Dates: {pg['application_start_date']} to {pg['application_end_date']} | Contact: {pg.get('contact_email')} ({pg.get('helpline')})"
            )

        conn.execute(
            """
            INSERT INTO college_info (id, college_name, address, email, phone, website, description)
            VALUES (1, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Example Engineering College",
                "Main Campus (Blocks A, B, C, Innovation Auditorium & Open Air Theatre)",
                primary_adm.get("contact_email", "admissions@examplecollege.edu.in"),
                primary_adm.get("helpline", "+91-422-2001100"),
                "https://examplecollege.edu.in",
                " | ".join(desc_parts) if desc_parts else "Engineering and Technology Institution",
            ),
        )
        stats["college_info"] = 1

        # 2. Departments & Courses
        faculty_list = data.get("faculty_details", [])
        hod_by_dept_code = {}
        for fac in faculty_list:
            if "head" in str(fac.get("designation", "")).lower():
                hod_by_dept_code[fac.get("dept_code")] = fac.get("name")
        # Fallback if a department has an Associate Professor listed as sole lead
        for fac in faculty_list:
            code = fac.get("dept_code")
            if code and code not in hod_by_dept_code:
                hod_by_dept_code[code] = fac.get("name")

        dept_id_by_code = {}
        course_id_by_code = {}

        for item in data.get("courses_and_departments", []):
            code = item["dept_code"]
            dept_name = item["department_name"]
            labs = ", ".join(item.get("key_labs", []))
            dept_desc = (
                f"Code: {code} | Intake: {item.get('intake_capacity')} | "
                f"Accreditation: {item.get('accreditation')} | Key Labs: {labs}"
            )
            cur = conn.execute(
                "INSERT INTO departments (name, hod_name, description) VALUES (?, ?, ?)",
                (dept_name, hod_by_dept_code.get(code), dept_desc),
            )
            dept_id = cur.lastrowid
            dept_id_by_code[code] = dept_id

            course_title = f"{item['degree']} {dept_name} ({code})"
            cur_c = conn.execute(
                """
                INSERT INTO courses (name, department_id, duration, degree_type, description)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    course_title,
                    dept_id,
                    f"{item.get('duration_years', 4)} Years",
                    item.get("degree"),
                    f"Intake: {item.get('intake_capacity')} seats | {item.get('accreditation')} | Labs: {labs}",
                ),
            )
            course_id_by_code[code] = cur_c.lastrowid

        stats["departments"] = len(dept_id_by_code)
        stats["courses"] = len(course_id_by_code)

        # 3. Faculty
        for fac in faculty_list:
            qual_details = (
                f"{fac.get('qualification', '')} | Exp: {fac.get('experience_years')} yrs | "
                f"Specialization: {fac.get('specialization')} | Office: {fac.get('office')}"
            )
            conn.execute(
                """
                INSERT INTO faculty (name, email, designation, department_id, qualification)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    fac["name"],
                    fac.get("email"),
                    f"{fac.get('designation')} ({fac.get('faculty_id')})",
                    dept_id_by_code.get(fac.get("dept_code")),
                    qual_details,
                ),
            )
        stats["faculty"] = len(faculty_list)

        # 4. Fee Structure
        fees = data.get("fee_structure", [])
        for fee in fees:
            code = fee["dept_code"]
            other_fee = float(fee.get("development_fee_inr", 0)) + float(
                fee.get("exam_fee_per_year_inr", 0)
            )
            year_label = (
                f"{fee.get('billing_cycle', 'Annual')} - {fee.get('quota')} "
                f"(Hostel & Mess: ₹{fee.get('hostel_and_mess_per_year_inr')}/yr, "
                f"Bus: ₹{fee.get('bus_transport_per_year_inr')}/yr)"
            )
            conn.execute(
                """
                INSERT INTO fees (course_id, academic_year, tuition_fee, other_fee)
                VALUES (?, ?, ?, ?)
                """,
                (
                    course_id_by_code.get(code),
                    year_label,
                    float(fee.get("tuition_fee_inr", 0)),
                    other_fee,
                ),
            )
        stats["fees"] = len(fees)

        # 5. Exam Timetable
        exams = data.get("exam_timetable", [])
        for ex in exams:
            code = ex["dept_code"]
            subject_label = f"{ex['subject_code']} - {ex['subject_name']}"
            time_label = f"{ex.get('session_time')} | Hall: {ex.get('hall')} ({ex.get('exam_session')})"
            conn.execute(
                """
                INSERT INTO exams (course_id, subject, exam_date, exam_time, semester)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    course_id_by_code.get(code),
                    subject_label,
                    ex["date"],
                    time_label,
                    ex.get("semester"),
                ),
            )
        stats["exams"] = len(exams)

        # 6. College Events
        events = data.get("college_events", [])
        for ev in events:
            desc = (
                f"Category: {ev.get('category')} | Organizer: {ev.get('organizer_dept')} | "
                f"Registration Fee: ₹{ev.get('registration_fee_inr', 0)} | "
                f"Team Size: {ev.get('team_size')} ({ev.get('event_id')})"
            )
            conn.execute(
                """
                INSERT INTO events (title, description, event_date, location)
                VALUES (?, ?, ?, ?)
                """,
                (ev["title"], desc, ev["date"], ev.get("venue")),
            )
        stats["events"] = len(events)

        conn.commit()
    finally:
        conn.close()

    # 7. Index JSON document into RAG (documents table + ChromaDB)
    raw_bytes = json_path.read_bytes()
    fs = FileStorage(
        stream=io.BytesIO(raw_bytes),
        filename=json_path.name,
        content_type="application/json",
    )
    try:
        doc = save_and_index_document(
            file_storage=fs,
            category="General college information",
            title="College Complete Information Dataset (Admissions, Courses, Fees, Exams, Events, Faculty)",
            uploaded_by=admin_id,
        )
        stats["rag_document_chunks"] = doc["chunk_count"]
    except DuplicateDocumentError:
        stats["rag_document_chunks"] = "already_indexed"

    return stats


if __name__ == "__main__":
    result = load_college_json()
    print("College JSON dataset loaded into EduBot:", result)
