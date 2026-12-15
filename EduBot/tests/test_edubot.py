import io
from pathlib import Path

import pytest
from docx import Document as DocxDocument
from werkzeug.security import generate_password_hash

from backend.ai import gemini_service, rag_service
from backend.app import create_app
from backend.services.security import reset_all_rate_limits
from database.db import get_db


@pytest.fixture()
def isolated_app(tmp_path, monkeypatch):
    """Create an isolated Flask app pointing at temporary DB, uploads, and Chroma dirs."""
    db_path = tmp_path / "test_edubot.db"
    upload_dir = tmp_path / "uploads"
    chroma_dir = tmp_path / "chroma_db"

    monkeypatch.setenv("SECRET_KEY", "test_secret_key_for_pytest_suite_12345")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("UPLOAD_FOLDER", str(upload_dir))
    monkeypatch.setenv("CHROMA_PERSIST_DIRECTORY", str(chroma_dir))
    monkeypatch.setenv("GEMINI_API_KEY", "")

    rag_service._CHROMA_CLIENTS.clear()
    reset_all_rate_limits()

    application = create_app()
    application.config["TESTING"] = True

    # Seed an admin user directly in the isolated test DB
    conn = get_db()
    try:
        conn.execute(
            """
            INSERT INTO users (name, email, password, role, is_active)
            VALUES (?, ?, ?, 'admin', 1)
            """,
            ("Test Admin", "admin@edubot.test", generate_password_hash("AdminPass123")),
        )
        conn.commit()
    finally:
        conn.close()

    yield application


@pytest.fixture()
def client(isolated_app):
    return isolated_app.test_client()


def get_csrf(client) -> str:
    res = client.get("/api/csrf-token")
    assert res.status_code == 200
    return res.get_json()["csrf_token"]


def register_and_login_student(client, name="Alice Student", email="alice@edubot.test", password="Password123"):
    csrf = get_csrf(client)
    reg = client.post(
        "/api/register",
        json={"name": name, "email": email, "password": password, "role": "admin"},
        headers={"X-CSRF-Token": csrf},
    )
    assert reg.status_code == 201

    login = client.post(
        "/api/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": csrf},
    )
    assert login.status_code == 200
    payload = login.get_json()
    assert payload["user"]["role"] == "student"  # public registration cannot create admin
    return payload["csrf_token"]


def login_admin(client):
    csrf = get_csrf(client)
    res = client.post(
        "/api/login",
        json={"email": "admin@edubot.test", "password": "AdminPass123"},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 200
    payload = res.get_json()
    assert payload["user"]["role"] == "admin"
    return payload["csrf_token"]


def test_health_and_csrf_protection(client):
    for endpoint in ("/health", "/api/health"):
        health = client.get(endpoint)
        assert health.status_code == 200
        assert health.get_json()["status"] == "ok"
        assert health.get_json()["database"] == "connected"

    # Missing CSRF token on state-changing endpoint must fail with 403
    res = client.post("/api/register", json={"name": "Bob", "email": "bob@test.com", "password": "Password123"})
    assert res.status_code == 403


def test_auth_registration_login_profile_and_rate_limit(client):
    csrf = register_and_login_student(client)

    # Duplicate email returns 409
    dup = client.post(
        "/api/register",
        json={"name": "Alice 2", "email": "alice@edubot.test", "password": "Password123"},
        headers={"X-CSRF-Token": csrf},
    )
    assert dup.status_code == 409

    # /api/me returns exact expected structure
    me = client.get("/api/me")
    assert me.status_code == 200
    me_data = me.get_json()
    assert me_data["authenticated"] is True
    assert me_data["user"]["role"] == "student"

    # Update profile name & password
    upd = client.put(
        "/api/me",
        json={
            "name": "Alice Updated",
            "current_password": "Password123",
            "new_password": "NewPassword456",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert upd.status_code == 200
    assert upd.get_json()["user"]["name"] == "Alice Updated"

    # Logout clears session
    out = client.post("/api/logout", headers={"X-CSRF-Token": csrf})
    assert out.status_code == 200
    assert client.get("/api/me").status_code == 401

    # Rate limit after repeated wrong passwords
    csrf = get_csrf(client)
    for _ in range(8):
        bad = client.post(
            "/api/login",
            json={"email": "alice@edubot.test", "password": "WrongPassword"},
            headers={"X-CSRF-Token": csrf},
        )
        assert bad.status_code == 401

    limited = client.post(
        "/api/login",
        json={"email": "alice@edubot.test", "password": "NewPassword456"},
        headers={"X-CSRF-Token": csrf},
    )
    assert limited.status_code == 429


def _build_minimal_pdf(text: str) -> bytes:
    """Create a valid single-page PDF with uncompressed Type1 text stream."""
    safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe_text}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def test_rbac_blocks_students_from_admin_apis(client):
    assert client.get("/api/college/departments").status_code == 401
    assert client.get("/admin").status_code == 302

    csrf = register_and_login_student(client)
    assert client.get("/admin").status_code == 302
    assert client.get("/api/college/departments").status_code == 200
    assert client.get("/api/admin/dashboard-stats").status_code == 403
    assert (
        client.post(
            "/api/college/departments",
            json={"name": "Unauthorized Dept"},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 403
    )


def test_admin_crud_search_filter_and_student_status(client):
    student_csrf = register_and_login_student(client, name="Ravi Kumar", email="ravi@edubot.test")
    client.post("/api/logout", headers={"X-CSRF-Token": student_csrf})

    admin_csrf = login_admin(client)
    assert client.get("/admin").status_code == 200

    # College profile + unsafe website URL rejection
    bad_site = client.put(
        "/api/college/profile",
        json={"college_name": "Summit Engineering College", "website": "javascript:alert(1)"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert bad_site.status_code == 400

    prof_put = client.put(
        "/api/college/profile",
        json={
            "college_name": "Summit Engineering College",
            "address": "42 Knowledge Park, Bengaluru",
            "email": "info@summit.edu",
            "phone": "+91 80 1234 5678",
            "website": "https://summit.edu",
            "description": "Premier engineering college.",
        },
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert prof_put.status_code == 200
    assert client.get("/api/college/profile").get_json()["profile"]["college_name"] == "Summit Engineering College"

    # Departments
    d1 = client.post(
        "/api/college/departments",
        json={"name": "AI and Data Science", "hod_name": "Dr. Meera Nair", "description": "AI & ML"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert d1.status_code == 201
    dept_id = d1.get_json()["id"]

    d2 = client.post(
        "/api/college/departments",
        json={"name": "Mechanical Engineering", "hod_name": "Dr. Arjun Rao"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert d2.status_code == 201

    search_depts = client.get("/api/college/departments?q=Meera").get_json()["data"]
    assert len(search_depts) == 1
    assert search_depts[0]["name"] == "AI and Data Science"

    # Courses
    c1 = client.post(
        "/api/college/courses",
        json={
            "name": "B.Tech AI & Data Science",
            "department_id": dept_id,
            "duration": "4 Years",
            "degree_type": "Undergraduate",
        },
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert c1.status_code == 201
    course_id = c1.get_json()["id"]

    filtered_courses = client.get(f"/api/college/courses?department_id={dept_id}").get_json()["data"]
    assert len(filtered_courses) == 1
    assert filtered_courses[0]["department_name"] == "AI and Data Science"

    # Faculty
    f1 = client.post(
        "/api/college/faculty",
        json={
            "name": "Prof. Kavya Iyer",
            "email": "kavya@summit.edu",
            "designation": "Associate Professor",
            "department_id": dept_id,
            "qualification": "Ph.D.",
        },
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert f1.status_code == 201

    # Fees (check total_fee and negative validation)
    bad_fee = client.post(
        "/api/college/fees",
        json={"course_id": course_id, "tuition_fee": -100},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert bad_fee.status_code == 400

    fee_res = client.post(
        "/api/college/fees",
        json={"course_id": course_id, "academic_year": "2026-27", "tuition_fee": 95000, "other_fee": 5000},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert fee_res.status_code == 201
    fees_list = client.get("/api/college/fees").get_json()["data"]
    assert fees_list[0]["total_fee"] == 100000.0

    # Exams + semester filter
    ex_res = client.post(
        "/api/college/exams",
        json={
            "course_id": course_id,
            "subject": "Machine Learning",
            "exam_date": "2026-12-20",
            "exam_time": "10:00 AM",
            "semester": 5,
        },
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert ex_res.status_code == 201
    assert len(client.get("/api/college/exams?semester=5").get_json()["data"]) == 1
    assert len(client.get("/api/college/exams?semester=2").get_json()["data"]) == 0

    # Events + date filter
    ev_res = client.post(
        "/api/college/events",
        json={"title": "AI Hackathon", "event_date": "2026-12-22", "location": "Auditorium"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert ev_res.status_code == 201
    event_id = ev_res.get_json()["id"]
    assert len(client.get("/api/college/events?date=2026-12-22").get_json()["data"]) == 1

    # Full PUT + DELETE CRUD checks across resources
    assert client.put(
        f"/api/college/departments/{dept_id}",
        json={"hod_name": "Dr. Meera K."},
        headers={"X-CSRF-Token": admin_csrf},
    ).status_code == 200
    assert client.put(
        f"/api/college/courses/{course_id}",
        json={"duration": "4 Years Full-Time"},
        headers={"X-CSRF-Token": admin_csrf},
    ).status_code == 200
    faculty_id = f1.get_json()["id"]
    assert client.put(
        f"/api/college/faculty/{faculty_id}",
        json={"designation": "Professor"},
        headers={"X-CSRF-Token": admin_csrf},
    ).status_code == 200
    fee_id = fee_res.get_json()["id"]
    assert client.put(
        f"/api/college/fees/{fee_id}",
        json={"other_fee": 7500},
        headers={"X-CSRF-Token": admin_csrf},
    ).status_code == 200
    exam_id = ex_res.get_json()["id"]
    assert client.put(
        f"/api/college/exams/{exam_id}",
        json={"exam_time": "09:30 AM"},
        headers={"X-CSRF-Token": admin_csrf},
    ).status_code == 200
    assert client.put(
        f"/api/college/events/{event_id}",
        json={"location": "Main Block"},
        headers={"X-CSRF-Token": admin_csrf},
    ).status_code == 200

    assert client.delete(f"/api/college/events/{event_id}", headers={"X-CSRF-Token": admin_csrf}).status_code == 200
    assert client.delete(f"/api/college/exams/{exam_id}", headers={"X-CSRF-Token": admin_csrf}).status_code == 200
    assert client.delete(f"/api/college/fees/{fee_id}", headers={"X-CSRF-Token": admin_csrf}).status_code == 200
    assert client.delete(f"/api/college/faculty/{faculty_id}", headers={"X-CSRF-Token": admin_csrf}).status_code == 200
    assert client.delete(f"/api/college/courses/{course_id}", headers={"X-CSRF-Token": admin_csrf}).status_code == 200
    assert client.delete(f"/api/college/departments/{d2.get_json()['id']}", headers={"X-CSRF-Token": admin_csrf}).status_code == 200

    # Dashboard stats after cleanup
    stats = client.get("/api/admin/dashboard-stats").get_json()["stats"]
    assert stats["departments"] == 1
    assert stats["courses"] == 0
    assert stats["students"] == 1

    # Student management + deactivation
    students = client.get("/api/admin/students?q=Ravi").get_json()["data"]
    assert len(students) == 1
    assert "password" not in students[0]
    student_id = students[0]["id"]

    deact = client.patch(
        f"/api/admin/students/{student_id}/status",
        json={"is_active": False},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert deact.status_code == 200

    # Deactivated student cannot log in
    client.post("/api/logout", headers={"X-CSRF-Token": admin_csrf})
    csrf = get_csrf(client)
    blocked_login = client.post(
        "/api/login",
        json={"email": "ravi@edubot.test", "password": "Password123"},
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked_login.status_code == 403


def test_rag_document_upload_retrieval_and_deletion(client, tmp_path):
    admin_csrf = login_admin(client)

    # 1. TXT upload + indexing
    txt_bytes = (
        b"Admission Procedure 2026: Applicants must submit high school transcripts, "
        b"transfer certificate, passport photos, and national ID before June 30."
    )
    up_txt = client.post(
        "/api/admin/documents",
        data={
            "title": "Admissions Handbook 2026",
            "category": "Admissions",
            "file": (io.BytesIO(txt_bytes), "admissions_2026.txt"),
        },
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert up_txt.status_code == 201
    doc_payload = up_txt.get_json()["document"]
    doc_id = doc_payload["id"]
    assert doc_payload["chunk_count"] >= 1

    # 2. Duplicate hash rejection (409)
    dup_txt = client.post(
        "/api/admin/documents",
        data={
            "title": "Duplicate Handbook",
            "category": "Admissions",
            "file": (io.BytesIO(txt_bytes), "admissions_copy.txt"),
        },
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert dup_txt.status_code == 409

    # 3. DOCX upload + indexing
    docx_buf = io.BytesIO()
    word_doc = DocxDocument()
    word_doc.add_paragraph("Hostel and Transport Rules: Campus shuttle buses operate from 7:30 AM.")
    word_doc.save(docx_buf)
    docx_buf.seek(0)
    up_docx = client.post(
        "/api/admin/documents",
        data={
            "title": "Campus Transport Policy",
            "category": "General college information",
            "file": (docx_buf, "transport_policy.docx"),
        },
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert up_docx.status_code == 201

    # 3b. PDF upload + pypdf extraction + indexing
    pdf_bytes = _build_minimal_pdf("Scholarship Deadline: Merit scholarship applications close on August 15.")
    up_pdf = client.post(
        "/api/admin/documents",
        data={
            "title": "Scholarship Circular PDF",
            "category": "Fees",
            "file": (io.BytesIO(pdf_bytes), "scholarship.pdf"),
        },
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert up_pdf.status_code == 201
    pdf_hits = rag_service.retrieve_relevant_chunks("When is the merit scholarship deadline?", top_k=3)
    assert any(h["filename"] == "scholarship.pdf" for h in pdf_hits)

    # 3c. CSV dataset upload + summary & row indexing, plus empty-row CSV rejection
    empty_csv = b"student_id,age,preferred_stream\n,,\n,,\n"
    up_empty_csv = client.post(
        "/api/admin/documents",
        data={
            "title": "Empty Admission CSV",
            "category": "Admissions",
            "file": (io.BytesIO(empty_csv), "empty_admissions.csv"),
        },
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert up_empty_csv.status_code == 400

    csv_bytes = (
        b"student_id,preferred_stream,entrance_exam,entrance_score,board_percentage\n"
        b"S001,Computer Science,JEE,94,91.5\n"
        b"S002,AI and Data Science,JEE,96,93.0\n"
    )
    up_csv = client.post(
        "/api/admin/documents",
        data={
            "title": "College Admission Dataset",
            "category": "Admissions",
            "file": (io.BytesIO(csv_bytes), "college_admission.csv"),
        },
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert up_csv.status_code == 201
    csv_doc_id = up_csv.get_json()["document"]["id"]
    csv_hits = rag_service.retrieve_relevant_chunks("What is the average entrance_score for AI and Data Science?", top_k=3)
    assert any(h["filename"] == "college_admission.csv" for h in csv_hits)

    # Verify structured SQL dataset analytics & matching row context
    from backend.services.dataset_service import query_datasets_context
    ds_text, ds_sources = query_datasets_context("What is the average entrance_score for AI and Data Science?")
    assert "Dataset Summary: 2 records" in ds_text
    assert "avg_entrance_score=96.00" in ds_text
    assert any(s["filename"] == "college_admission.csv" for s in ds_sources)

    # Deleting CSV document removes structured dataset rows too via cascade
    assert client.delete(f"/api/admin/documents/{csv_doc_id}", headers={"X-CSRF-Token": admin_csrf}).status_code == 200
    ds_text_after, _ = query_datasets_context("AI and Data Science")
    assert ds_text_after == ""

    # 3d. JSON document upload + extraction + ChromaDB retrieval
    json_bytes = (
        b'{"admission_information": [{"admission_id": "ADM-2026-UG", "helpline": "+91-422-2001100"}]}'
    )
    up_json = client.post(
        "/api/admin/documents",
        data={
            "title": "College JSON Info",
            "category": "General college information",
            "file": (io.BytesIO(json_bytes), "college_info.json"),
        },
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert up_json.status_code == 201
    json_hits = rag_service.retrieve_relevant_chunks("What is the UG admission helpline ADM-2026-UG?", top_k=3)
    assert any(h["filename"] == "college_info.json" for h in json_hits)

    # 4. Invalid/empty upload rejection
    bad_ext = client.post(
        "/api/admin/documents",
        data={
            "category": "Admissions",
            "file": (io.BytesIO(b"executable"), "script.exe"),
        },
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert bad_ext.status_code == 400

    # 5. Real ChromaDB semantic retrieval
    hits = rag_service.retrieve_relevant_chunks("What documents are required for admission?", top_k=3)
    assert len(hits) >= 1
    assert any(h["filename"] == "admissions_2026.txt" for h in hits)

    # 6. Delete document removes DB record + file + ChromaDB vectors
    del_res = client.delete(f"/api/admin/documents/{doc_id}", headers={"X-CSRF-Token": admin_csrf})
    assert del_res.status_code == 200

    remaining_hits = rag_service.retrieve_relevant_chunks("transfer certificate admission", top_k=5)
    assert all(h["doc_id"] != doc_id for h in remaining_hits)


def test_chatbot_missing_key_and_grounded_gemini_flow(client, monkeypatch):
    # Populate DB & RAG first as admin
    admin_csrf = login_admin(client)
    client.put(
        "/api/college/profile",
        json={"college_name": "Horizon College", "address": "100 Main Campus Rd"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    client.post(
        "/api/college/departments",
        json={"name": "AI and Data Science", "hod_name": "Dr. Vikram Rao"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    client.post(
        "/api/admin/documents",
        data={
            "title": "Admission Checklist",
            "category": "Admissions",
            "file": (io.BytesIO(b"Required documents: 10th Marksheet, 12th Marksheet, ID Proof."), "checklist.txt"),
        },
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": admin_csrf},
    )
    client.post("/api/logout", headers={"X-CSRF-Token": admin_csrf})

    student_csrf = register_and_login_student(client)

    # Without GEMINI_API_KEY, returns clean 503 and does not leave orphaned conversation
    no_key = client.post(
        "/api/chat",
        json={"message": "Who is the HOD of AI and Data Science?"},
        headers={"X-CSRF-Token": student_csrf},
    )
    assert no_key.status_code == 503
    assert client.get("/api/conversations").get_json()["data"] == []

    # With GEMINI_API_KEY + mocked genai.Client verifying grounded prompt contents
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-for-mock-test")
    captured_prompts = []

    class FakeResponse:
        text = "The HOD of AI and Data Science is Dr. Vikram Rao. [Source: checklist.txt]"

    class FakeModels:
        def generate_content(self, model, contents, config):
            captured_prompts.append(contents)
            return FakeResponse()

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr(gemini_service.genai, "Client", FakeClient)

    chat_res = client.post(
        "/api/chat",
        json={"message": "Who is the HOD of AI and Data Science and what documents are needed for admission?"},
        headers={"X-CSRF-Token": student_csrf},
    )
    assert chat_res.status_code == 200
    body = chat_res.get_json()
    assert body["success"] is True
    assert "Dr. Vikram Rao" in body["reply"]["content"]
    assert len(captured_prompts) == 1
    assert "Dr. Vikram Rao" in captured_prompts[0]
    assert "10th Marksheet" in captured_prompts[0]
    assert any(s["filename"] == "checklist.txt" for s in body["reply"]["sources"])

    conv_id = body["conversation"]["id"]
    convs = client.get("/api/conversations").get_json()["data"]
    assert len(convs) == 1
    assert convs[0]["message_count"] == 2

    conv_detail = client.get(f"/api/conversations/{conv_id}").get_json()
    assert len(conv_detail["messages"]) == 2

    del_conv = client.delete(f"/api/conversations/{conv_id}", headers={"X-CSRF-Token": student_csrf})
    assert del_conv.status_code == 200
    assert client.get("/api/conversations").get_json()["data"] == []
