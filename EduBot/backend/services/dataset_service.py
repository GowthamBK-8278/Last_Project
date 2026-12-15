import csv
import json
import re
from pathlib import Path

from database.db import get_db


def parse_csv_records(file_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read a CSV file and return (headers, non_empty_rows)."""
    with file_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return [], []
        headers = [h.strip() for h in reader.fieldnames if h and h.strip()]
        if not headers:
            return [], []

        valid_rows: list[dict[str, str]] = []
        for raw_row in reader:
            cleaned = {h: (raw_row.get(h) or "").strip() for h in headers}
            if any(cleaned.values()):
                valid_rows.append(cleaned)

    return headers, valid_rows


def _try_float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def compute_dataset_analytics(headers: list[str], rows: list[dict[str, str]]) -> str:
    """Compute exact summary statistics and grouped breakdowns for a CSV dataset."""
    if not headers or not rows:
        return ""

    numeric_cols: list[str] = []
    categorical_cols: list[str] = []

    for col in headers:
        vals = [r[col] for r in rows if r[col]]
        if not vals:
            continue
        parsed = [_try_float(v) for v in vals]
        if all(num is not None for num in parsed):
            numeric_cols.append(col)
        else:
            categorical_cols.append(col)

    lines = [f"Dataset Summary: {len(rows)} records | Columns: {', '.join(headers)}"]

    for col in numeric_cols:
        nums = [float(r[col]) for r in rows if r[col] and _try_float(r[col]) is not None]
        if nums:
            avg = sum(nums) / len(nums)
            lines.append(
                f"Overall {col} (n={len(nums)}): min={min(nums):g}, max={max(nums):g}, avg={avg:.2f}"
            )

    for col in categorical_cols:
        counts: dict[str, int] = {}
        for r in rows:
            val = r[col]
            if val:
                counts[val] = counts.get(val, 0) + 1
        if not counts:
            continue
        # Skip high-cardinality ID columns from full value listing
        if len(counts) == len(rows) and len(rows) > 15:
            lines.append(f"Column '{col}': {len(counts)} unique identifiers (sample: {', '.join(list(counts.keys())[:5])})")
            continue
        sorted_counts = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:15]
        breakdown = ", ".join(f"{k}: {cnt}" for k, cnt in sorted_counts)
        lines.append(f"Distribution of {col}: {breakdown}")

    # Grouped numeric averages for low-cardinality categorical columns
    score_cols = [c for c in numeric_cols if c.lower() not in ("id", "student_id", "age")] or numeric_cols[:3]
    for cat_col in categorical_cols:
        distinct = {r[cat_col] for r in rows if r[cat_col]}
        if not (2 <= len(distinct) <= 15):
            continue
        group_lines = []
        for group_val in sorted(distinct):
            group_rows = [r for r in rows if r[cat_col] == group_val]
            metrics = [f"count={len(group_rows)}"]
            for num_col in score_cols[:3]:
                vals = [float(r[num_col]) for r in group_rows if _try_float(r[num_col]) is not None]
                if vals:
                    metrics.append(f"avg_{num_col}={sum(vals) / len(vals):.2f} (min={min(vals):g}, max={max(vals):g})")
            group_lines.append(f"  - {group_val}: {', '.join(metrics)}")
        if group_lines:
            lines.append(f"Breakdown by {cat_col}:\n" + "\n".join(group_lines))

    return "\n".join(lines).strip()


def format_csv_for_rag(file_path: Path) -> str:
    """Format CSV summary + individual rows for ChromaDB chunk indexing."""
    headers, rows = parse_csv_records(file_path)
    if not rows:
        return ""
    summary = compute_dataset_analytics(headers, rows)
    row_lines = [
        f"Record {idx}: " + ", ".join(f"{col}={row[col]}" for col in headers if row[col])
        for idx, row in enumerate(rows, start=1)
    ]
    return summary + "\n\n" + "\n".join(row_lines)


def save_dataset_to_db(
    connection,
    document_id: int,
    name: str,
    filename: str,
    file_path: Path,
) -> int:
    """Persist structured CSV rows and analytics summary into SQLite."""
    headers, rows = parse_csv_records(file_path)
    if not rows:
        return 0

    summary = compute_dataset_analytics(headers, rows)
    cursor = connection.execute(
        """
        INSERT INTO datasets (document_id, name, filename, row_count, columns_json, summary_text)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (document_id, name, filename, len(rows), json.dumps(headers), summary),
    )
    dataset_id = cursor.lastrowid

    connection.executemany(
        "INSERT INTO dataset_rows (dataset_id, row_index, row_json) VALUES (?, ?, ?)",
        [(dataset_id, idx, json.dumps(row)) for idx, row in enumerate(rows, start=1)],
    )
    return len(rows)


def query_datasets_context(question: str, max_matching_rows: int = 20) -> tuple[str, list[dict]]:
    """Build exact dataset analytics and question-matched row records for Gemini."""
    connection = get_db()
    try:
        datasets = connection.execute(
            "SELECT id, name, filename, row_count, columns_json, summary_text FROM datasets ORDER BY id DESC"
        ).fetchall()
        if not datasets:
            return "", []

        tokens = [
            t for t in re.findall(r"[A-Za-z0-9_.-]+", question.lower())
            if len(t) >= 2 and t not in {
                "the", "and", "for", "with", "what", "who", "when", "where", "how",
                "many", "are", "is", "in", "of", "to", "from", "this", "that", "about",
                "show", "give", "tell", "list", "dataset", "data", "records", "average",
            }
        ]

        blocks: list[str] = []
        sources: list[dict] = []

        for ds in datasets:
            sources.append({
                "filename": ds["filename"],
                "title": ds["name"],
                "category": "Dataset",
            })
            block_parts = [
                f"[Dataset: {ds['name']} | File: {ds['filename']} | Rows: {ds['row_count']}]",
                ds["summary_text"],
            ]

            rows = connection.execute(
                "SELECT row_index, row_json FROM dataset_rows WHERE dataset_id = ? ORDER BY row_index ASC",
                (ds["id"],),
            ).fetchall()

            parsed_rows = [(r["row_index"], json.loads(r["row_json"])) for r in rows]
            matched: list[tuple[int, int, dict]] = []

            if tokens:
                for row_idx, row_dict in parsed_rows:
                    haystack = " ".join(str(v).lower() for v in row_dict.values())
                    score = sum(1 for tok in tokens if tok in haystack)
                    if score > 0:
                        matched.append((score, row_idx, row_dict))
                matched.sort(key=lambda item: (-item[0], item[1]))

            if matched:
                top_matches = matched[:max_matching_rows]
                block_parts.append(
                    f"Matching Records ({len(matched)} total matches, showing up to {len(top_matches)}):"
                )
                for _, row_idx, row_dict in top_matches:
                    fields = ", ".join(f"{k}={v}" for k, v in row_dict.items() if v)
                    block_parts.append(f"  - Row {row_idx}: {fields}")
            elif parsed_rows:
                sample = parsed_rows[:5]
                block_parts.append("Sample Records:")
                for row_idx, row_dict in sample:
                    fields = ", ".join(f"{k}={v}" for k, v in row_dict.items() if v)
                    block_parts.append(f"  - Row {row_idx}: {fields}")

            blocks.append("\n".join(block_parts))

        return "\n\n".join(blocks), sources
    finally:
        connection.close()

