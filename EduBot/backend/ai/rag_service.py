import json
import os
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

from backend.services.dataset_service import format_csv_for_rag
from database.db import BASE_DIR

_CHROMA_CLIENTS: dict[str, object] = {}


def get_chroma_dir() -> Path:
    """Resolve the ChromaDB persistence directory."""
    configured = (
        os.getenv("CHROMA_PERSIST_DIRECTORY") or os.getenv("CHROMA_DIR") or ""
    ).strip()
    if not configured:
        if os.getenv("RENDER", "").lower() == "true" and Path("/var/data").exists():
            configured = "/var/data/chroma_db"
        else:
            configured = "database/chroma_db"
    path = Path(configured)
    if not path.is_absolute():
        path = BASE_DIR / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def _get_collection():
    """Return the persistent ChromaDB collection for EduBot documents."""
    import chromadb

    chroma_dir = str(get_chroma_dir().resolve())
    client = _CHROMA_CLIENTS.get(chroma_dir)
    if client is None:
        client = chromadb.PersistentClient(path=chroma_dir)
        _CHROMA_CLIENTS[chroma_dir] = client
    return client.get_or_create_collection(name="edubot_documents")


def extract_text_from_file(file_path: Path, file_type: str) -> str:
    """Extract readable plain text from PDF, DOCX, or TXT files."""
    ext = file_type.lower().lstrip(".")

    if ext == "txt":
        return file_path.read_text(encoding="utf-8", errors="replace").strip()

    if ext == "pdf":
        reader = PdfReader(str(file_path))
        pages = []
        for page in reader.pages:
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(text)
        return "\n\n".join(pages).strip()

    if ext == "docx":
        doc = DocxDocument(str(file_path))
        parts = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return "\n".join(parts).strip()

    if ext == "csv":
        return format_csv_for_rag(file_path)

    if ext == "json":
        return _extract_json_document(file_path)

    raise ValueError(f"Unsupported file type: {file_type}")


def _format_json_item(value, indent: int = 0) -> list[str]:
    prefix = "  " * indent
    lines: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            label = str(k).replace("_", " ").title()
            if isinstance(v, list):
                if all(not isinstance(item, (dict, list)) for item in v):
                    lines.append(f"{prefix}- {label}: {', '.join(str(x) for x in v)}")
                else:
                    lines.append(f"{prefix}{label}:")
                    for item in v:
                        lines.extend(_format_json_item(item, indent + 1))
                        lines.append("")
            elif isinstance(v, dict):
                lines.append(f"{prefix}{label}:")
                lines.extend(_format_json_item(v, indent + 1))
            else:
                lines.append(f"{prefix}- {label}: {v}")
    elif isinstance(value, list):
        for item in value:
            lines.extend(_format_json_item(item, indent))
    else:
        lines.append(f"{prefix}{value}")
    return lines


def _extract_json_document(file_path: Path) -> str:
    """Convert structured JSON college data into readable grounded text sections."""
    raw = file_path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return ""
    data = json.loads(raw)
    if not data:
        return ""
    lines = _format_json_item(data)
    return "\n".join(line for line in lines if line is not None).strip()


def split_text_into_chunks(text: str, chunk_size: int = 800, overlap: int = 150) -> list[str]:
    """Split text into overlapping chunks suitable for semantic retrieval."""
    cleaned = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if not cleaned:
        return []

    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    length = len(cleaned)

    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            # Prefer breaking on a newline or sentence/word boundary
            split_at = max(
                cleaned.rfind("\n", start + chunk_size // 2, end),
                cleaned.rfind(". ", start + chunk_size // 2, end),
                cleaned.rfind(" ", start + chunk_size // 2, end),
            )
            if split_at > start:
                end = split_at + 1

        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)

        if end >= length:
            break
        start = max(end - overlap, start + 1)

    return chunks


def index_document_chunks(
    doc_id: int,
    title: str,
    original_filename: str,
    category: str,
    chunks: list[str],
) -> int:
    """Index text chunks into ChromaDB with document metadata."""
    if not chunks:
        return 0

    collection = _get_collection()
    ids = [f"doc_{doc_id}_chunk_{idx}" for idx in range(len(chunks))]
    metadatas = [
        {
            "doc_id": int(doc_id),
            "title": title,
            "filename": original_filename,
            "category": category,
            "chunk_index": idx,
        }
        for idx in range(len(chunks))
    ]
    collection.upsert(ids=ids, documents=chunks, metadatas=metadatas)
    return len(chunks)


def delete_document_vectors(doc_id: int) -> None:
    """Remove all indexed chunks belonging to a document ID from ChromaDB."""
    collection = _get_collection()
    collection.delete(where={"doc_id": int(doc_id)})


def retrieve_relevant_chunks(
    query: str,
    top_k: int = 5,
    category: str | None = None,
) -> list[dict]:
    """Retrieve the top matching document chunks from ChromaDB."""
    collection = _get_collection()
    total = collection.count()
    if total == 0 or not query.strip():
        return []

    n_results = min(top_k, total)
    query_kwargs = {
        "query_texts": [query.strip()],
        "n_results": n_results,
    }
    if category:
        query_kwargs["where"] = {"category": category}

    results = collection.query(**query_kwargs)
    documents = (results.get("documents") or [[]])[0]
    metadatas = (results.get("metadatas") or [[]])[0]
    distances = (results.get("distances") or [[]])[0]

    # If filtered by category yielded nothing, fall back to searching all documents
    if not documents and category:
        results = collection.query(query_texts=[query.strip()], n_results=n_results)
        documents = (results.get("documents") or [[]])[0]
        metadatas = (results.get("metadatas") or [[]])[0]
        distances = (results.get("distances") or [[]])[0]

    hits: list[dict] = []
    for idx, content in enumerate(documents):
        meta = metadatas[idx] if idx < len(metadatas) else {}
        dist = distances[idx] if idx < len(distances) else None
        hits.append({
            "content": content,
            "doc_id": meta.get("doc_id"),
            "title": meta.get("title") or meta.get("filename") or "College Document",
            "filename": meta.get("filename") or "College Document",
            "category": meta.get("category") or "General college information",
            "distance": dist,
        })
    return hits
