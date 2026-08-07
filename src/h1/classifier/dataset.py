"""Load the frozen pre-registration draw.

`out/sample.jsonl` is tracked in git because `header.drawn_at` embeds
wall-clock time: a same-seed re-run reproduces the records but not the
published SHA-256. The hash is the anchor that ties a label set to a specific
draw, so verifying it is not optional here.
"""

import hashlib
import json
from pathlib import Path

DRAW_PATH = Path(__file__).parent.parent.parent.parent / "out" / "sample.jsonl"

DRAW_SHA256 = "bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9"

# Carried into the eval log so covariate checks — in particular whether turn
# count alone recovers the label — need only the log.
METADATA_FIELDS = (
    "conversation_hash",
    "gwa_id",
    "gwa_name",
    "n_turns",
    "n_matched_tasks",
    "primary_task_id",
    "draw_order",
    "shard",
    "model",
    "timestamp",
    "toxic",
    "redacted",
)


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_draw(path=DRAW_PATH, expected_sha256=DRAW_SHA256) -> tuple[dict, list[dict]]:
    """Return (header, sample records). Pass expected_sha256=None to skip the check."""
    path = Path(path)
    if expected_sha256 is not None:
        actual = file_sha256(path)
        if actual != expected_sha256:
            raise ValueError(
                f"{path} sha256 {actual} does not match expected {expected_sha256}"
            )
    header = None
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if obj.get("record_type") == "header":
            header = obj
        else:
            records.append(obj)
    if header is None:
        raise ValueError(f"{path} has no header record")
    return header, records


def sample_metadata(record: dict) -> dict:
    """The covariates, without the transcript."""
    return {field: record.get(field) for field in METADATA_FIELDS}
