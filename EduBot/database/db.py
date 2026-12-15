import os
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def get_db_path() -> Path:
    """Resolve the SQLite database path from environment or default location."""
    configured = os.getenv("DATABASE_PATH", "").strip()
    if not configured:
        if os.getenv("RENDER", "").lower() == "true" and Path("/var/data").exists():
            configured = "/var/data/edubot.db"
        else:
            configured = "database/edubot.db"
    path = Path(configured)
    if not path.is_absolute():
        path = BASE_DIR / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_db() -> sqlite3.Connection:
    """Open a SQLite connection with Row factory and foreign keys enabled."""
    connection = sqlite3.connect(get_db_path(), timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _existing_columns(connection: sqlite3.Connection, table_name: str) -> set[str]:
    rows = connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {row["name"] for row in rows}


def _add_column_if_missing(
    connection: sqlite3.Connection,
    table_name: str,
    column_name: str,
    column_def: str,
    backfill_sql: str | None = None,
) -> None:
    if column_name not in _existing_columns(connection, table_name):
        connection.execute(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}"
        )
        if backfill_sql:
            connection.execute(backfill_sql)


def init_db() -> None:
    """Create missing tables/indexes and run safe additive column migrations."""
    connection = get_db()

    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        # 1. Users
        connection.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'student'
                    CHECK(role IN ('student', 'admin')),
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 2. College Profile
        connection.execute("""
            CREATE TABLE IF NOT EXISTS college_info (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                college_name TEXT NOT NULL,
                address TEXT,
                email TEXT,
                phone TEXT,
                website TEXT,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 3. Departments
        connection.execute("""
            CREATE TABLE IF NOT EXISTS departments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                hod_name TEXT,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 4. Courses
        connection.execute("""
            CREATE TABLE IF NOT EXISTS courses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                department_id INTEGER,
                duration TEXT,
                degree_type TEXT,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(department_id)
                    REFERENCES departments(id)
                    ON DELETE SET NULL
            )
        """)

        # 5. Faculty
        connection.execute("""
            CREATE TABLE IF NOT EXISTS faculty (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT,
                designation TEXT,
                department_id INTEGER,
                qualification TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(department_id)
                    REFERENCES departments(id)
                    ON DELETE SET NULL
            )
        """)

        # 6. Fee Structure
        connection.execute("""
            CREATE TABLE IF NOT EXISTS fees (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_id INTEGER,
                academic_year TEXT,
                tuition_fee REAL NOT NULL,
                other_fee REAL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(course_id)
                    REFERENCES courses(id)
                    ON DELETE SET NULL
            )
        """)

        # 7. Exam Timetable
        connection.execute("""
            CREATE TABLE IF NOT EXISTS exams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_id INTEGER,
                subject TEXT NOT NULL,
                exam_date TEXT NOT NULL,
                exam_time TEXT,
                semester INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(course_id)
                    REFERENCES courses(id)
                    ON DELETE SET NULL
            )
        """)

        # 8. College Events
        connection.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT,
                event_date TEXT NOT NULL,
                location TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 9. Documents (RAG Knowledge Base)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL UNIQUE,
                file_type TEXT NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                category TEXT NOT NULL,
                content_hash TEXT NOT NULL UNIQUE,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                uploaded_by INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(uploaded_by)
                    REFERENCES users(id)
                    ON DELETE SET NULL
            )
        """)

        # 10. Conversations
        connection.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL DEFAULT 'New Conversation',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE
            )
        """)

        # 11. Messages
        connection.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                sender TEXT NOT NULL CHECK(sender IN ('user', 'assistant')),
                content TEXT NOT NULL,
                sources_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(conversation_id)
                    REFERENCES conversations(id)
                    ON DELETE CASCADE
            )
        """)

        # 12. Structured CSV Datasets
        connection.execute("""
            CREATE TABLE IF NOT EXISTS datasets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL UNIQUE,
                name TEXT NOT NULL,
                filename TEXT NOT NULL,
                row_count INTEGER NOT NULL DEFAULT 0,
                columns_json TEXT NOT NULL,
                summary_text TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(document_id)
                    REFERENCES documents(id)
                    ON DELETE CASCADE
            )
        """)

        # 13. Structured Dataset Rows
        connection.execute("""
            CREATE TABLE IF NOT EXISTS dataset_rows (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dataset_id INTEGER NOT NULL,
                row_index INTEGER NOT NULL,
                row_json TEXT NOT NULL,
                FOREIGN KEY(dataset_id)
                    REFERENCES datasets(id)
                    ON DELETE CASCADE
            )
        """)

        # Safe additive migrations for pre-existing tables
        _add_column_if_missing(
            connection, "users", "is_active", "INTEGER NOT NULL DEFAULT 1"
        )
        _add_column_if_missing(
            connection,
            "users",
            "updated_at",
            "TEXT",
            "UPDATE users SET updated_at = COALESCE(created_at, CURRENT_TIMESTAMP) WHERE updated_at IS NULL",
        )

        for table in (
            "college_info",
            "departments",
            "courses",
            "faculty",
            "fees",
            "exams",
            "events",
        ):
            _add_column_if_missing(
                connection,
                table,
                "created_at",
                "TEXT",
                f"UPDATE {table} SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL",
            )
            _add_column_if_missing(
                connection,
                table,
                "updated_at",
                "TEXT",
                f"UPDATE {table} SET updated_at = COALESCE(created_at, CURRENT_TIMESTAMP) WHERE updated_at IS NULL",
            )

        # Indexes
        indexes = [
            "CREATE INDEX IF NOT EXISTS idx_users_role ON users(role)",
            "CREATE INDEX IF NOT EXISTS idx_courses_department ON courses(department_id)",
            "CREATE INDEX IF NOT EXISTS idx_faculty_department ON faculty(department_id)",
            "CREATE INDEX IF NOT EXISTS idx_fees_course ON fees(course_id)",
            "CREATE INDEX IF NOT EXISTS idx_exams_course ON exams(course_id)",
            "CREATE INDEX IF NOT EXISTS idx_exams_semester ON exams(semester)",
            "CREATE INDEX IF NOT EXISTS idx_events_date ON events(event_date)",
            "CREATE INDEX IF NOT EXISTS idx_documents_category ON documents(category)",
            "CREATE INDEX IF NOT EXISTS idx_conversations_user ON conversations(user_id)",
            "CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id)",
            "CREATE INDEX IF NOT EXISTS idx_datasets_document ON datasets(document_id)",
            "CREATE INDEX IF NOT EXISTS idx_dataset_rows_dataset ON dataset_rows(dataset_id)",
        ]
        for idx_sql in indexes:
            connection.execute(idx_sql)

        connection.commit()
    finally:
        connection.close()


if __name__ == "__main__":
    init_db()
    print("EduBot database initialized successfully!")
