"""Export judgments to a tidy CSV and an Inspect-compatible dataset."""

import csv
import json
import sqlite3
from pathlib import Path

from h1.labels import bucket

_LATEST = """
SELECT j.*, s.gwa_id, s.gwa_name, s.n_turns, s.n_matched_tasks,
       s.conversation_hash, s.conversation_json, s.draw_order,
       s.toxic, s.redacted
FROM judgments j
JOIN samples s ON s.sample_id = j.sample_id
WHERE j.judgment_id IN (
    SELECT max(judgment_id) FROM judgments
    GROUP BY rater_id, sample_id, phase
)
ORDER BY j.rater_id, s.draw_order
"""

# judgment_id first: the store is append-only and revisions are the point, so
# an exported row needs a stable key back into `judgments` to be auditable.
_CSV_FIELDS = [
    "judgment_id",
    "rater_id", "sample_id", "phase", "label", "bucket", "confidence",
    "adequacy", "note", "unratable_reason", "gwa_id", "gwa_name", "n_turns",
    "n_matched_tasks", "toxic", "redacted", "draw_order", "started_at",
    "submitted_at", "harness_version",
]


def latest_judgments(conn: sqlite3.Connection) -> list[dict]:
    """One row per rater, sample and phase — the most recent revision."""
    return [dict(r) for r in conn.execute(_LATEST)]


def write_ratings_csv(conn: sqlite3.Connection, path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in latest_judgments(conn):
            row["bucket"] = bucket(row["label"]) if row["label"] else ""
            writer.writerow(row)


def write_inspect_dataset(conn: sqlite3.Connection, path, rater_id: str) -> None:
    """Emit {input, target, metadata} for one rater's labelled samples."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in latest_judgments(conn):
            if row["rater_id"] != rater_id or not row["label"]:
                continue
            fh.write(
                json.dumps(
                    {
                        "input": json.loads(row["conversation_json"]),
                        "target": row["label"],
                        "metadata": {
                            "sample_id": row["sample_id"],
                            "conversation_hash": row["conversation_hash"],
                            "gwa_id": row["gwa_id"],
                            "gwa_name": row["gwa_name"],
                            "n_turns": row["n_turns"],
                            "n_matched_tasks": row["n_matched_tasks"],
                            "rater_id": row["rater_id"],
                            "confidence": row["confidence"],
                        },
                    }
                )
                + "\n"
            )
