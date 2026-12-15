import logging
import os
import time

from dotenv import dotenv_values
from flask import current_app, has_app_context
from google import genai
from google.genai import types

from backend.ai.rag_service import retrieve_relevant_chunks
from backend.services.dataset_service import query_datasets_context
from database.db import BASE_DIR, get_db

logger = logging.getLogger(__name__)


class AIServiceUnavailableError(RuntimeError):
    """Raised when Gemini API is unconfigured or fails."""


CATEGORY_KEYWORDS = {
    "college_info": ["college", "address", "location", "contact", "email", "phone", "website", "about", "helpline"],
    "departments": ["department", "dept", "hod", "head of department", "head", "branch", "lab", "labs", "intake", "accreditation", "nba", "naac", "cse", "ece", "aids", "mech"],
    "courses": ["course", "program", "degree", "duration", "syllabus", "b.e", "b.tech", "m.e", "mba", "intake", "lab", "cse", "ece", "aids", "mech"],
    "faculty": ["faculty", "professor", "lecturer", "teacher", "staff", "hod", "head", "qualification", "designation", "office", "specialization", "experience"],
    "fees": ["fee", "fees", "tuition", "development", "hostel", "mess", "bus", "transport", "quota", "management", "counselling", "payment", "cost", "scholarship", "amount"],
    "exams": ["exam", "examination", "timetable", "schedule", "semester", "test", "date", "hall", "room", "cs3501", "cs3502", "ec3501", "ad3501"],
    "events": ["event", "fest", "workshop", "symposium", "hackathon", "cultural", "codesprint", "electrofest", "activity", "upcoming", "registration"],
    "admissions": ["admission", "admissions", "apply", "eligibility", "documents", "required", "procedure", "enrollment", "tnea", "tancet", "ceeta", "gate", "ug", "pg"],
}

CATEGORY_TO_DOC_CATEGORY = {
    "admissions": "Admissions",
    "courses": "Courses",
    "departments": "Departments",
    "fees": "Fees",
    "exams": "Examinations",
    "events": "Events",
}


def classify_question(question: str) -> list[str]:
    """Identify relevant college categories for a student's question."""
    lowered = question.lower()
    matched = [
        cat
        for cat, keywords in CATEGORY_KEYWORDS.items()
        if any(kw in lowered for kw in keywords)
    ]
    if not matched:
        return ["college_info", "departments", "courses", "faculty", "fees", "exams", "events"]
    if "college_info" not in matched:
        matched.append("college_info")
    return matched


def fetch_verified_db_context(categories: list[str]) -> str:
    """Query SQLite for verified college records relevant to the question."""
    connection = get_db()
    sections: list[str] = []

    try:
        if "college_info" in categories:
            profile = connection.execute("SELECT * FROM college_info WHERE id = 1").fetchone()
            if profile:
                sections.append(
                    "College Profile:\n"
                    f"- Name: {profile['college_name']}\n"
                    f"- Address: {profile['address'] or 'Not specified'}\n"
                    f"- Email: {profile['email'] or 'Not specified'}\n"
                    f"- Phone: {profile['phone'] or 'Not specified'}\n"
                    f"- Website: {profile['website'] or 'Not specified'}\n"
                    f"- Description: {profile['description'] or 'Not specified'}"
                )
            else:
                sections.append("College Profile: No college profile information is currently stored.")

        if "departments" in categories or "faculty" in categories:
            depts = connection.execute("SELECT name, hod_name, description FROM departments ORDER BY name").fetchall()
            if depts:
                lines = [
                    f"- {d['name']} | HOD: {d['hod_name'] or 'Not assigned'} | {d['description'] or ''}".strip()
                    for d in depts
                ]
                sections.append("Departments:\n" + "\n".join(lines))
            else:
                sections.append("Departments: No departments are currently stored.")

        if "courses" in categories or "fees" in categories or "exams" in categories:
            courses = connection.execute(
                """
                SELECT c.name, c.duration, c.degree_type, c.description, d.name AS department_name
                FROM courses c
                LEFT JOIN departments d ON c.department_id = d.id
                ORDER BY c.name
                """
            ).fetchall()
            if courses:
                lines = [
                    f"- {c['name']} ({c['degree_type'] or 'Degree N/A'}, Duration: {c['duration'] or 'N/A'}, Department: {c['department_name'] or 'General'})"
                    + (f" — {c['description']}" if c["description"] else "")
                    for c in courses
                ]
                sections.append("Courses:\n" + "\n".join(lines))
            else:
                sections.append("Courses: No courses are currently stored.")

        if "faculty" in categories:
            faculty = connection.execute(
                """
                SELECT f.name, f.designation, f.qualification, f.email, d.name AS department_name
                FROM faculty f
                LEFT JOIN departments d ON f.department_id = d.id
                ORDER BY f.name
                """
            ).fetchall()
            if faculty:
                lines = [
                    f"- {f['name']} ({f['designation'] or 'Faculty'}, Dept: {f['department_name'] or 'General'}, Qual: {f['qualification'] or 'N/A'}, Email: {f['email'] or 'N/A'})"
                    for f in faculty
                ]
                sections.append("Faculty:\n" + "\n".join(lines))
            else:
                sections.append("Faculty: No faculty records are currently stored.")

        if "fees" in categories:
            fees = connection.execute(
                """
                SELECT f.academic_year, f.tuition_fee, f.other_fee, c.name AS course_name
                FROM fees f
                LEFT JOIN courses c ON f.course_id = c.id
                ORDER BY f.id DESC
                """
            ).fetchall()
            if fees:
                lines = [
                    f"- Course: {row['course_name'] or 'General'} | Year: {row['academic_year'] or 'N/A'} | Tuition: {row['tuition_fee']} | Other: {row['other_fee'] or 0} | Total: {float(row['tuition_fee']) + float(row['other_fee'] or 0)}"
                    for row in fees
                ]
                sections.append("Fee Structure:\n" + "\n".join(lines))
            else:
                sections.append("Fee Structure: No fee records are currently stored.")

        if "exams" in categories:
            exams = connection.execute(
                """
                SELECT e.subject, e.exam_date, e.exam_time, e.semester, c.name AS course_name
                FROM exams e
                LEFT JOIN courses c ON e.course_id = c.id
                ORDER BY e.exam_date ASC
                """
            ).fetchall()
            if exams:
                lines = [
                    f"- {e['subject']} (Course: {e['course_name'] or 'General'}, Semester: {e['semester'] or 'N/A'}, Date: {e['exam_date']}, Time: {e['exam_time'] or 'TBA'})"
                    for e in exams
                ]
                sections.append("Examination Timetable:\n" + "\n".join(lines))
            else:
                sections.append("Examination Timetable: No examination records are currently stored.")

        if "events" in categories:
            events = connection.execute(
                "SELECT title, event_date, location, description FROM events ORDER BY event_date ASC"
            ).fetchall()
            if events:
                lines = [
                    f"- {ev['title']} | Date: {ev['event_date']} | Location: {ev['location'] or 'Campus'}"
                    + (f" | {ev['description']}" if ev["description"] else "")
                    for ev in events
                ]
                sections.append("College Events:\n" + "\n".join(lines))
            else:
                sections.append("College Events: No upcoming college events are currently stored.")

    finally:
        connection.close()

    return "\n\n".join(sections)


def _format_rag_context(chunks: list[dict]) -> str:
    if not chunks:
        return "Uploaded College Documents: No matching uploaded document excerpts were found."

    lines = []
    for idx, chunk in enumerate(chunks, start=1):
        lines.append(
            f"[Excerpt {idx} | File: {chunk['filename']} | Category: {chunk['category']}]\n{chunk['content']}"
        )
    return "Uploaded College Documents:\n" + "\n\n".join(lines)


def answer_student_question(question: str, history: list[dict] | None = None) -> dict:
    """Classify question, gather verified DB + RAG context, and query Gemini."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    is_testing = has_app_context() and bool(current_app.config.get("TESTING"))
    if not api_key and not is_testing:
        env_values = dotenv_values(BASE_DIR / ".env")
        api_key = str(env_values.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise AIServiceUnavailableError(
            "AI Assistant is not configured yet. Please set GEMINI_API_KEY in the server .env file."
        )

    categories = classify_question(question)
    doc_category = next(
        (CATEGORY_TO_DOC_CATEGORY[c] for c in categories if c in CATEGORY_TO_DOC_CATEGORY),
        None,
    )

    db_context = fetch_verified_db_context(categories)
    dataset_context, dataset_sources = query_datasets_context(question)
    rag_chunks = retrieve_relevant_chunks(question, top_k=6)
    rag_context = _format_rag_context(rag_chunks)

    history_lines = []
    for item in (history or [])[-6:]:
        role_label = "Student" if item["sender"] == "user" else "EduBot"
        history_lines.append(f"{role_label}: {item['content']}")
    history_block = "\n".join(history_lines) if history_lines else "No previous turns."

    system_instruction = (
        "You are EduBot, an official AI College Management Assistant.\n"
        "STRICT GROUNDING RULES:\n"
        "1. Answer ONLY using the Verified College Database Records, Structured Datasets, and Uploaded College Documents provided below.\n"
        "2. NEVER invent, guess, or extrapolate college fees, exam dates, faculty details, course details, dataset metrics, or admission deadlines.\n"
        "3. Prioritize the Verified College Database Records whenever structured database facts exist, and use the pre-computed Structured Dataset statistics/rows for admission dataset questions.\n"
        "4. When you use information from Uploaded College Documents or Structured Datasets, explicitly cite the filename in brackets, e.g. [Source: filename.csv].\n"
        "5. If the requested information is missing from the database records, datasets, and uploaded documents, clearly state that the information is not currently available in the college records and suggest contacting the college administration.\n"
        "6. Format answers clearly with concise headings or bullet points when listing multiple items."
    )

    dataset_section = (
        f"=== STRUCTURED COLLEGE DATASETS (SQL & ANALYTICS) ===\n{dataset_context}\n\n"
        if dataset_context
        else ""
    )

    user_prompt = (
        f"=== VERIFIED COLLEGE DATABASE RECORDS ===\n{db_context}\n\n"
        f"{dataset_section}"
        f"=== UPLOADED COLLEGE DOCUMENTS (RAG) ===\n{rag_context}\n\n"
        f"=== RECENT CONVERSATION HISTORY ===\n{history_block}\n\n"
        f"=== STUDENT QUESTION ===\n{question}"
    )

    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

    last_error = None
    answer_text = ""
    for attempt in range(2):
        try:
            client = genai.Client(api_key=api_key)
            response = client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.2,
                ),
            )
            answer_text = (getattr(response, "text", None) or "").strip()
            if not answer_text:
                raise AIServiceUnavailableError("The AI service returned an empty response. Please try again.")
            last_error = None
            break
        except AIServiceUnavailableError as exc:
            last_error = exc
            break
        except Exception as exc:
            last_error = exc
            logger.warning("Gemini API call failed (attempt %d): %s", attempt + 1, exc)
            if attempt == 0:
                time.sleep(1.5)

    if last_error is not None:
        if isinstance(last_error, AIServiceUnavailableError):
            raise last_error
        raise AIServiceUnavailableError(
            "Unable to reach the Gemini AI service right now. Please verify your API key and try again."
        ) from last_error

    unique_sources: list[dict] = []
    seen_files: set[str] = set()
    for src in dataset_sources:
        fname = src["filename"]
        if fname not in seen_files:
            seen_files.add(fname)
            unique_sources.append(src)
    for chunk in rag_chunks:
        fname = chunk["filename"]
        if fname not in seen_files:
            seen_files.add(fname)
            unique_sources.append({
                "filename": fname,
                "title": chunk["title"],
                "category": chunk["category"],
            })

    return {
        "answer": answer_text,
        "categories": categories,
        "sources": unique_sources,
    }
