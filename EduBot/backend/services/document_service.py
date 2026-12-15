import hashlib
import os
import uuid
from pathlib import Path

from werkzeug.utils import secure_filename

from backend.ai.rag_service import (
    delete_document_vectors,
    extract_text_from_file,
    index_document_chunks,
    split_text_into_chunks,
)
from backend.services.dataset_service import save_dataset_to_db
from database.db import BASE_DIR, get_db

ALLOWED_EXTENSIONS = {"pdf", "docx", "txt", "csv", "json"}

DOCUMENT_CATEGORIES = [
    "Admissions",
    "Courses",
    "Departments",
    "Fees",
    "Examinations",
    "Events",
    "General college information",
]


def get_upload_dir() -> Path:
    """Resolve the secure document upload directory."""
    configured = (os.getenv("UPLOAD_FOLDER") or os.getenv("UPLOAD_DIR") or "").strip()
    if not configured:
        if os.getenv("RENDER", "").lower() == "true" and Path("/var/data").exists():
            configured = "/var/data/documents"
        else:
            configured = "documents"
    path = Path(configured)
    if not path.is_absolute():
        path = BASE_DIR / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_max_upload_bytes() -> int:
    try:
        mb = int(os.getenv("MAX_UPLOAD_MB", "10"))
    except ValueError:
        mb = 10
    return max(mb, 1) * 1024 * 1024


class DocumentValidationError(ValueError):
    """Raised when an uploaded document fails validation."""


class DuplicateDocumentError(ValueError):
    """Raised when an identical document has already been indexed."""


def save_and_index_document(file_storage, category: str, title: str | None, uploaded_by: int) -> dict:
    """Validate, store, extract text, and index an uploaded college document."""
    if file_storage is None or not file_storage.filename:
        raise DocumentValidationError("Please select a file to upload.")

    if category not in DOCUMENT_CATEGORIES:
        raise DocumentValidationError("Please select a valid document category.")

    safe_original = secure_filename(file_storage.filename)
    if not safe_original or "." not in safe_original:
        raise DocumentValidationError("Invalid filename.")

    ext = safe_original.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentValidationError("Only PDF, DOCX, TXT, CSV, and JSON files are supported.")

    raw_bytes = file_storage.read()
    if not raw_bytes:
        raise DocumentValidationError("The uploaded file is empty.")

    max_bytes = get_max_upload_bytes()
    if len(raw_bytes) > max_bytes:
        raise DocumentValidationError(
            f"File exceeds the maximum allowed size of {max_bytes // (1024 * 1024)} MB."
        )

    content_hash = hashlib.sha256(raw_bytes).hexdigest()
    doc_title = (title or "").strip() or safe_original

    connection = get_db()
    stored_filename = f"{uuid.uuid4().hex}_{safe_original}"
    file_path = get_upload_dir() / stored_filename

    try:
        existing = connection.execute(
            "SELECT id, title FROM documents WHERE content_hash = ?",
            (content_hash,),
        ).fetchone()
        if existing is not None:
            raise DuplicateDocumentError(
                f"This document is already indexed as '{existing['title']}'."
            )

        file_path.write_bytes(raw_bytes)

        extracted = extract_text_from_file(file_path, ext)
        chunks = split_text_into_chunks(extracted)
        if not chunks:
            raise DocumentValidationError(
                "Could not extract any readable text from the uploaded document."
            )

        cursor = connection.execute(
            """
            INSERT INTO documents (
                title, original_filename, stored_filename, file_type,
                file_size, category, content_hash, chunk_count, uploaded_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_title,
                safe_original,
                stored_filename,
                ext,
                len(raw_bytes),
                category,
                content_hash,
                len(chunks),
                uploaded_by,
            ),
        )
        doc_id = cursor.lastrowid

        if ext == "csv":
            save_dataset_to_db(
                connection=connection,
                document_id=doc_id,
                name=doc_title,
                filename=safe_original,
                file_path=file_path,
            )

        index_document_chunks(
            doc_id=doc_id,
            title=doc_title,
            original_filename=safe_original,
            category=category,
            chunks=chunks,
        )
        connection.commit()

        row = connection.execute(
            """
            SELECT d.*, u.name AS uploaded_by_name
            FROM documents d
            LEFT JOIN users u ON d.uploaded_by = u.id
            WHERE d.id = ?
            """,
            (doc_id,),
        ).fetchone()
        return dict(row)

    except (DocumentValidationError, DuplicateDocumentError):
        connection.rollback()
        if file_path.exists():
            file_path.unlink(missing_ok=True)
        raise

    except Exception as exc:
        connection.rollback()
        if file_path.exists():
            file_path.unlink(missing_ok=True)
        raise RuntimeError("Failed to process and index document.") from exc

    finally:
        connection.close()


def remove_document(doc_id: int) -> bool:
    """Delete a document record, its stored file, and its ChromaDB vectors."""
    connection = get_db()
    try:
        row = connection.execute(
            "SELECT id, stored_filename FROM documents WHERE id = ?",
            (doc_id,),
        ).fetchone()
        if row is None:
            return False

        delete_document_vectors(doc_id)

        file_path = get_upload_dir() / row["stored_filename"]
        if file_path.exists():
            file_path.unlink(missing_ok=True)

        connection.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        connection.commit()
        return True
    finally:
        connection.close()
