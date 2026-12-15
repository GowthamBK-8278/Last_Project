import io
import os
import sys
from pathlib import Path

from werkzeug.datastructures import FileStorage

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.services.document_service import DuplicateDocumentError, save_and_index_document
from database.db import get_db, init_db


def _find_admission_csv() -> Path | None:
    candidates = [
        BASE_DIR / "datasets" / "College_Admission-selected-columns.csv",
        BASE_DIR.parent / "College_Admission-selected-columns.csv",
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def seed_all() -> dict:
    """Safely populate college tables and bind the admission CSV dataset without overwriting existing users."""
    init_db()
    conn = get_db()
    summary = {"seeded": [], "skipped": []}

    try:
        admin_row = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' ORDER BY id ASC LIMIT 1"
        ).fetchone()
        admin_id = admin_row["id"] if admin_row else None

        # 1. College Profile
        if conn.execute("SELECT COUNT(*) FROM college_info").fetchone()[0] == 0:
            conn.execute(
                """
                INSERT INTO college_info (id, college_name, address, email, phone, website, description)
                VALUES (1, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Horizon Institute of Technology",
                    "101 Knowledge Park, Electronic City, Bengaluru 560100",
                    "admissions@horizontech.edu",
                    "+91 80 4120 8800",
                    "https://horizontech.edu",
                    "NAAC A+ accredited engineering and technology institute offering undergraduate and postgraduate programs in AI, Computer Science, Electronics, Mechanical, and Civil Engineering.",
                ),
            )
            summary["seeded"].append("college_info")
        else:
            summary["skipped"].append("college_info")

        # 2. Departments (preserve existing rows, fill missing standard departments)
        existing_depts = {
            row["name"]: row["id"]
            for row in conn.execute("SELECT id, name FROM departments").fetchall()
        }
        # Update placeholder HOD if left as 'Test HOD'
        conn.execute(
            """
            UPDATE departments
            SET hod_name = 'Dr. Meera Krishnan', updated_at = CURRENT_TIMESTAMP
            WHERE name = 'Artificial Intelligence and Data Science' AND hod_name = 'Test HOD'
            """
        )

        dept_defs = [
            ("Artificial Intelligence and Data Science", "Dr. Meera Krishnan", "Focused on Machine Learning, Deep Learning, NLP, and Big Data Analytics."),
            ("Computer Science and Engineering", "Dr. Arvind Subramanian", "Covers Algorithms, Cloud Computing, Cybersecurity, and Full-Stack Systems."),
            ("Electronics and Communication", "Dr. Kavitha Rao", "Specializes in VLSI, Embedded Systems, IoT, and Signal Processing."),
            ("Mechanical Engineering", "Dr. Rajeshwar Verma", "Robotics, CAD/CAM, Thermal Engineering, and Smart Manufacturing."),
            ("Civil Engineering", "Dr. Sunita Deshmukh", "Structural Engineering, Sustainable Infrastructure, and Smart Cities."),
        ]
        for name, hod, desc in dept_defs:
            if name not in existing_depts:
                cur = conn.execute(
                    "INSERT INTO departments (name, hod_name, description) VALUES (?, ?, ?)",
                    (name, hod, desc),
                )
                existing_depts[name] = cur.lastrowid
                summary["seeded"].append(f"department:{name}")

        # 3. Courses
        if conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 0:
            course_defs = [
                ("B.Tech AI & Data Science", existing_depts["Artificial Intelligence and Data Science"], "4 Years", "Undergraduate", "Core AI, Machine Learning, Neural Networks, and Data Engineering."),
                ("M.Tech Data Science", existing_depts["Artificial Intelligence and Data Science"], "2 Years", "Postgraduate", "Advanced Statistical Modeling, Generative AI, and MLOps."),
                ("B.Tech Computer Science", existing_depts["Computer Science and Engineering"], "4 Years", "Undergraduate", "Software Engineering, Distributed Systems, and Security."),
                ("B.Tech Electronics & Communication", existing_depts["Electronics and Communication"], "4 Years", "Undergraduate", "VLSI Design, Embedded IoT, and Communication Networks."),
                ("B.Tech Mechanical Engineering", existing_depts["Mechanical Engineering"], "4 Years", "Undergraduate", "Mechatronics, CAD/CAM, and Thermal Systems."),
                ("B.Tech Civil Engineering", existing_depts["Civil Engineering"], "4 Years", "Undergraduate", "Structural Design and Geotechnical Engineering."),
            ]
            conn.executemany(
                "INSERT INTO courses (name, department_id, duration, degree_type, description) VALUES (?, ?, ?, ?, ?)",
                course_defs,
            )
            summary["seeded"].append("courses")

        course_map = {
            row["name"]: row["id"]
            for row in conn.execute("SELECT id, name FROM courses").fetchall()
        }

        # 4. Faculty
        if conn.execute("SELECT COUNT(*) FROM faculty").fetchone()[0] == 0:
            faculty_defs = [
                ("Dr. Meera Krishnan", "meera.k@horizontech.edu", "Professor & HOD", existing_depts["Artificial Intelligence and Data Science"], "Ph.D. in Artificial Intelligence (IISc)"),
                ("Prof. Rohan Kulkarni", "rohan.k@horizontech.edu", "Associate Professor", existing_depts["Artificial Intelligence and Data Science"], "Ph.D. in Natural Language Processing"),
                ("Dr. Arvind Subramanian", "arvind.s@horizontech.edu", "Professor & HOD", existing_depts["Computer Science and Engineering"], "Ph.D. in Distributed Systems"),
                ("Prof. Sneha Iyer", "sneha.i@horizontech.edu", "Assistant Professor", existing_depts["Computer Science and Engineering"], "M.Tech CSE, Cloud Architecture Specialist"),
                ("Dr. Kavitha Rao", "kavitha.r@horizontech.edu", "Professor & HOD", existing_depts["Electronics and Communication"], "Ph.D. in VLSI & Embedded Systems"),
                ("Dr. Rajeshwar Verma", "rajeshwar.v@horizontech.edu", "Professor & HOD", existing_depts["Mechanical Engineering"], "Ph.D. in Robotics & Automation"),
                ("Dr. Sunita Deshmukh", "sunita.d@horizontech.edu", "Professor & HOD", existing_depts["Civil Engineering"], "Ph.D. in Structural Engineering"),
            ]
            conn.executemany(
                "INSERT INTO faculty (name, email, designation, department_id, qualification) VALUES (?, ?, ?, ?, ?)",
                faculty_defs,
            )
            summary["seeded"].append("faculty")

        # 5. Fees
        if conn.execute("SELECT COUNT(*) FROM fees").fetchone()[0] == 0:
            fee_defs = [
                (course_map.get("B.Tech AI & Data Science"), "2026-2027", 115000, 12000),
                (course_map.get("M.Tech Data Science"), "2026-2027", 125000, 10000),
                (course_map.get("B.Tech Computer Science"), "2026-2027", 110000, 12000),
                (course_map.get("B.Tech Electronics & Communication"), "2026-2027", 98000, 10000),
                (course_map.get("B.Tech Mechanical Engineering"), "2026-2027", 90000, 9500),
                (course_map.get("B.Tech Civil Engineering"), "2026-2027", 85000, 9500),
            ]
            conn.executemany(
                "INSERT INTO fees (course_id, academic_year, tuition_fee, other_fee) VALUES (?, ?, ?, ?)",
                fee_defs,
            )
            summary["seeded"].append("fees")

        # 6. Exams
        if conn.execute("SELECT COUNT(*) FROM exams").fetchone()[0] == 0:
            exam_defs = [
                (course_map.get("B.Tech AI & Data Science"), "Deep Learning & Neural Networks", "2026-12-22", "09:30 AM - 12:30 PM", 5),
                (course_map.get("B.Tech AI & Data Science"), "Natural Language Processing", "2026-12-24", "09:30 AM - 12:30 PM", 5),
                (course_map.get("B.Tech Computer Science"), "Design & Analysis of Algorithms", "2026-12-23", "09:30 AM - 12:30 PM", 5),
                (course_map.get("B.Tech Computer Science"), "Cloud & Distributed Computing", "2026-12-27", "02:00 PM - 05:00 PM", 7),
                (course_map.get("B.Tech Electronics & Communication"), "VLSI System Design", "2026-12-26", "09:30 AM - 12:30 PM", 5),
                (course_map.get("M.Tech Data Science"), "Generative AI & RAG Systems", "2026-12-28", "10:00 AM - 01:00 PM", 3),
            ]
            conn.executemany(
                "INSERT INTO exams (course_id, subject, exam_date, exam_time, semester) VALUES (?, ?, ?, ?, ?)",
                exam_defs,
            )
            summary["seeded"].append("exams")

        # 7. Events
        if conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0:
            event_defs = [
                ("Horizon AI Hackathon 2026", "24-hour inter-collegiate hackathon on Generative AI, RAG, and Campus Automation.", "2026-12-29", "Main Innovation Auditorium"),
                ("Annual Tech & Research Symposium", "Keynote sessions by industry AI architects and student paper presentations.", "2027-01-10", "Dr. APJ Abdul Kalam Seminar Hall"),
                ("Spring Placement & Career Fair", "Pre-placement talks and technical interviews with 45+ partner tech companies.", "2027-01-22", "Placement Cell & Block B"),
            ]
            conn.executemany(
                "INSERT INTO events (title, description, event_date, location) VALUES (?, ?, ?, ?)",
                event_defs,
            )
            summary["seeded"].append("events")

        conn.commit()
    finally:
        conn.close()

    # 8. Bind Admission CSV Dataset & Admissions Guide via Document + Dataset + ChromaDB pipeline
    csv_path = _find_admission_csv()
    if csv_path and csv_path.exists():
        raw_bytes = csv_path.read_bytes()
        fs = FileStorage(
            stream=io.BytesIO(raw_bytes),
            filename=csv_path.name,
            content_type="text/csv",
        )
        try:
            save_and_index_document(
                file_storage=fs,
                category="Admissions",
                title="College Admission Applicant Dataset",
                uploaded_by=admin_id,
            )
            summary["seeded"].append(f"dataset:{csv_path.name}")
        except DuplicateDocumentError:
            summary["skipped"].append(f"dataset:{csv_path.name}")

    guide_text = (
        "Horizon Institute of Technology - Admission Procedure & Eligibility Guide 2026:\n"
        "1. Accepted Entrance Exams: JEE, CUET, STATE_CET for Undergraduate (B.Tech), and GATE for Postgraduate (M.Tech).\n"
        "2. Minimum Eligibility: At least 75% aggregate in 12th Board Examinations (Physics, Chemistry, Mathematics) and a valid entrance exam score.\n"
        "3. Required Documents for Admission: 10th Marksheet, 12th Marksheet, Entrance Exam Scorecard, Transfer Certificate, Government ID Proof, Category/EWS Certificate (if applicable), and 2 Passport Photographs.\n"
        "4. Admission Deadlines: Round 1 applications close on May 30, 2026; Merit Scholarship applications close on June 15, 2026; Classes commence August 3, 2026.\n"
        "5. Merit Scholarships: Applicants with 92%+ board percentage and 90+ entrance score qualify for a 25% tuition fee waiver.\n"
    ).encode("utf-8")
    guide_fs = FileStorage(
        stream=io.BytesIO(guide_text),
        filename="Admissions_Procedure_2026.txt",
        content_type="text/plain",
    )
    try:
        save_and_index_document(
            file_storage=guide_fs,
            category="Admissions",
            title="Admissions Procedure & Eligibility Guide 2026",
            uploaded_by=admin_id,
        )
        summary["seeded"].append("document:Admissions_Procedure_2026.txt")
    except DuplicateDocumentError:
        summary["skipped"].append("document:Admissions_Procedure_2026.txt")

    return summary


if __name__ == "__main__":
    result = seed_all()
    print("EduBot seed & dataset binding complete:", result)

