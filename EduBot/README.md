# EduBot — AI College Management Assistant

EduBot is a full-stack Flask + SQLite + ChromaDB + Google Gemini web application for college management and grounded AI student support.

## Features

- **Authentication & Security**: Student registration/login, admin RBAC, Werkzeug password hashing, session cookies (`HttpOnly`, `SameSite=Lax`, `Secure` in production), session-bound CSRF protection (`X-CSRF-Token`), and login rate limiting.
- **Admin Dashboard (`/admin`)**: Overview stats, College Profile, Departments, Courses, Faculty, Fee Structure, Examinations, College Events, Student Management (view/activate/deactivate), and RAG Document Management (PDF/DOCX/TXT upload, category tagging, deduplication, and vector cleanup).
- **Student Dashboard (`/`)**: Grounded Gemini AI Assistant with conversation history & document citations, plus dynamic views for College Info, Courses & Departments, Exam Timetable, Fee Structure, College Events, and Student Profile.
- **RAG Pipeline**: Extracts text from PDF, DOCX, and TXT files, chunks content, generates local ONNX embeddings (`all-MiniLM-L6-v2` via ChromaDB), and retrieves relevant excerpts alongside verified SQLite database records before calling Gemini.

## Local Setup

1. Activate the virtual environment and install dependencies:
   ```powershell
   cd EduBot
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Configure `.env` (copy from `.env.example`):
   ```env
   SECRET_KEY=<long-random-secret>
   COOKIE_SECURE=false
   GEMINI_API_KEY=<your-google-gemini-api-key>
   GEMINI_MODEL=gemini-2.5-flash
   DATABASE_PATH=database/edubot.db
   UPLOAD_FOLDER=documents
   CHROMA_PERSIST_DIRECTORY=database/chroma_db
   MAX_UPLOAD_MB=10
   ```

3. Create an administrator account (if needed):
   ```powershell
   python -m backend.create_admin
   ```

4. Run locally:
   ```powershell
   python -m backend.app
   ```
   Open `http://127.0.0.1:5000`.

## Testing

```powershell
pytest -v
```

## Production Deployment

Ephemeral container filesystems wipe local SQLite databases and uploaded files on restart. Always mount persistent disk storage at `/var/data` (on Render) and set:

- `DATABASE_PATH=/var/data/edubot.db`
- `UPLOAD_FOLDER=/var/data/documents`
- `CHROMA_PERSIST_DIRECTORY=/var/data/chroma_db`
- `COOKIE_SECURE=true`
- `SECRET_KEY=<random-secret>`
- `GEMINI_API_KEY=<your-gemini-key>`

Health check endpoint: `GET /health` (and `GET /api/health`).

- **Windows Production (Waitress)**:
  ```powershell
  python -m backend.wsgi
  ```
- **Render / Linux Production (Gunicorn)**:
  ```bash
  gunicorn --preload --workers 2 --threads 4 --timeout 120 --bind 0.0.0.0:$PORT backend.app:app
  ```
- **Docker**:
  ```bash
  docker build -t edubot .
  docker run -p 8000:8000 -v edubot_data:/var/data -e SECRET_KEY="..." -e GEMINI_API_KEY="..." edubot
  ```
