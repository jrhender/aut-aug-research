"""Load a classifier run's label file into the rating store.

The producing side (`h1.classifier`) writes a file rather than a database so a
run stays repeatable and inspectable without touching live judgments. This is
the consumer: it enforces the five rules of classifier spec section 8, which
exist because every one of them is a way for the reveal phase to be quietly
wrong rather than loudly broken.

1. `parse_error` records are skipped, never written as labels. The column is
   `NOT NULL` and the reveal screen renders whatever it finds, so importing one
   would ask a rater whether `parse_error` was the best categorization of a
   conversation. Skipped samples have no row, so the phase-2 gate refuses them
   automatically -- but they leave the denominator, so the count is reported.
2. Import after the blind phase, not during. Server-side blinding makes a
   mid-phase import safe and is tested; there is no gain in spending that
   guarantee. Refused unless `allow_incomplete_blind` says otherwise.
3. Many runs per database, one revealed. `run_id` is part of the key, so every
   judge can be stored; which one backs phase 2 is `set_reveal_run`, and it is
   a pre-registration decision (see `h1.db.set_reveal_run`).
4. `None` labels are imported like any other. They are a judgment the prompt
   solicits, and dropping them would restrict adequacy to the classifier's
   confident cases and inflate it.
5. The file is checked against itself and against the store. A header
   `draw_sha256` that differs from `run_config['sample_sha256']` means labels
   for conversations this database does not hold -- unjoinable, not merely
   incomparable. A record whose `model_id`, `prompt_version` or `run_id`
   disagrees with the header means a hand-edited or concatenated file, and
   picking a winner between the two is not this component's call.

Every refusal is a `ValueError` raised before anything is written, and the
whole import runs in one transaction, so a rejected file leaves no trace.
"""

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from h1.classifier.output import RECORD_COLUMNS
from h1.classifier.parse import PARSE_ERROR
from h1.labels import LABELS

# The header fields that become the `classifier_runs` row. `written_at` is the
# file's, `imported_at` is the store's, and they are deliberately different
# facts: a run written in one sitting can be imported in another.
_HEADER_COLUMNS = (
    "run_id",
    "model_id",
    "prompt_version",
    "renderer_version",
    "draw_sha256",
    "model_params",
    "inspect_version",
    "h1_version",
)

# What a record must agree with the header about. `run_id` is here rather than
# taken from the header alone because a concatenated file is exactly a file
# whose records disagree with its header about which run they came from.
_MUST_MATCH_HEADER = ("model_id", "prompt_version", "run_id")


def read_label_file(path) -> tuple[dict, list[dict]]:
    """Parse a label file into its header and its records.

    Structural validation only -- that the file is one header followed by
    labels, and that each carries the columns `write_labels` promises. Whether
    those values are *consistent* is `import_labels`' business, because that
    question involves the store.
    """
    path = Path(path)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"{path} is empty")

    header = json.loads(lines[0])
    if header.get("record_type") != "header":
        raise ValueError(
            f"{path}: first line is not a header record. A label file is one "
            "header line followed by one line per label."
        )
    missing = [column for column in _HEADER_COLUMNS if column not in header]
    if missing:
        raise ValueError(f"{path}: header is missing fields: {missing}")

    records = []
    for number, line in enumerate(lines[1:], start=2):
        record = json.loads(line)
        if record.get("record_type") != "label":
            raise ValueError(
                f"{path} line {number}: expected a label record, got "
                f"{record.get('record_type')!r}"
            )
        absent = [column for column in RECORD_COLUMNS if column not in record]
        if absent:
            raise ValueError(f"{path} line {number}: record is missing {absent}")
        records.append(record)

    if not records:
        raise ValueError(f"{path}: header with no labels")
    return header, records


def _check_against_header(path, header: dict, records: list[dict]) -> None:
    """Rule 5, the file-against-itself half."""
    for number, record in enumerate(records, start=2):
        for field in _MUST_MATCH_HEADER:
            if record[field] != header[field]:
                raise ValueError(
                    f"{path} line {number}: record {field} "
                    f"{record[field]!r} disagrees with the header's "
                    f"{header[field]!r}. A file whose records disagree with "
                    "its header was hand-edited or concatenated from two runs, "
                    "and which one to believe is not a question the importer "
                    "can answer."
                )


def _check_labels(path, records: list[dict]) -> None:
    """A label is one of the six, or `parse_error`. Nothing else is legible."""
    permitted = {*LABELS, PARSE_ERROR}
    for number, record in enumerate(records, start=2):
        if record["label"] not in permitted:
            raise ValueError(
                f"{path} line {number}: {record['label']!r} is not a permitted "
                f"label. Expected one of {sorted(permitted)}."
            )


def _check_sample_ids(conn, path, records: list[dict]) -> None:
    """Rule 5, the file-against-the-store half, at row granularity.

    `classifier_labels.sample_id` has no foreign key into `samples`, so an
    unknown id would insert cleanly and simply never join -- a label nothing
    ever reads, which is the failure mode the draw hash exists to prevent and
    this catches at a finer grain.
    """
    seen = Counter(record["sample_id"] for record in records)
    duplicated = sorted(sid for sid, count in seen.items() if count > 1)
    if duplicated:
        raise ValueError(
            f"{path}: {len(duplicated)} sample_id(s) appear more than once: "
            f"{duplicated[:5]}. One run labels each conversation once."
        )

    known = {row[0] for row in conn.execute("SELECT sample_id FROM samples")}
    unknown = sorted(set(seen) - known)
    if unknown:
        raise ValueError(
            f"{path}: {len(unknown)} sample_id(s) are not in this store's draw: "
            f"{unknown[:5]}. Labels that cannot join to a conversation are not "
            "importable."
        )


def _check_draw(conn, path, header: dict) -> None:
    """Rule 5's load-bearing check: same draw, or nothing."""
    row = conn.execute(
        "SELECT value FROM run_config WHERE key = 'sample_sha256'"
    ).fetchone()
    if row is None:
        raise ValueError(
            "this store has no sample loaded; load the draw before importing labels"
        )
    if row[0] != header["draw_sha256"]:
        raise ValueError(
            f"{path}: the run was made against draw {header['draw_sha256'][:12]}… "
            f"but this store holds {row[0][:12]}…. Labels for conversations that "
            "are not in this database are unjoinable, not merely incomparable."
        )


def blind_phase_shortfall(conn) -> dict[str, int]:
    """Raters with blind assignments they have not judged, and how many."""
    return {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT a.rater_id, count(*) FROM assignments a"
            " WHERE a.phase = 'blind' AND NOT EXISTS ("
            "   SELECT 1 FROM judgments j WHERE j.rater_id = a.rater_id"
            "   AND j.sample_id = a.sample_id AND j.phase = 'blind')"
            " GROUP BY a.rater_id"
        )
    }


def _write(conn, header: dict, records: list[dict]) -> None:
    """The run row and its labels, in one transaction.

    The foreign key means order matters: the run must exist before a label can
    reference it, and a failure part-way must take both back rather than leave
    labels whose instrument is unrecorded.
    """
    run_id = header["run_id"]
    with conn:
        conn.execute(
            "INSERT INTO classifier_runs (run_id, model_id, prompt_version,"
            " renderer_version, draw_sha256, model_params, inspect_version,"
            " h1_version, imported_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                header["model_id"],
                header["prompt_version"],
                header["renderer_version"],
                header["draw_sha256"],
                json.dumps(header["model_params"]),
                header["inspect_version"],
                header["h1_version"],
                datetime.now(UTC).isoformat(),
            ),
        )
        conn.executemany(
            "INSERT INTO classifier_labels (sample_id, run_id, label) VALUES (?, ?, ?)",
            [(record["sample_id"], run_id, record["label"]) for record in records],
        )


def import_labels(
    conn, path, *, allow_incomplete_blind: bool = False, dry_run: bool = False
) -> dict:
    """Import one label file. Returns a report; raises before writing anything.

    `dry_run` runs every check and builds the same report without writing.
    It skips the writes outright rather than writing inside a rolled-back
    transaction: `sqlite3.Connection` context managers do not nest, so an inner
    `with conn` would commit and a caller's outer rollback would silently do
    nothing -- a dry run that wrote.
    """
    path = Path(path)
    header, records = read_label_file(path)

    _check_draw(conn, path, header)
    _check_against_header(path, header, records)
    _check_labels(path, records)
    _check_sample_ids(conn, path, records)

    run_id = header["run_id"]
    if conn.execute(
        "SELECT 1 FROM classifier_runs WHERE run_id = ?", (run_id,)
    ).fetchone():
        raise ValueError(
            f"run {run_id!r} is already imported. A run is imported once; "
            "re-running the classifier produces a new run_id, and re-importing "
            "the same file would either duplicate provenance or silently "
            "overwrite labels a reveal sitting may already have shown."
        )

    if not allow_incomplete_blind:
        shortfall = blind_phase_shortfall(conn)
        if shortfall:
            raise ValueError(
                f"the blind phase is not complete: {shortfall} unjudged "
                "assignment(s) per rater. Import after the blind phase (rule 2) "
                "-- blinding is tested and would hold, but there is no gain in "
                "spending that guarantee. Pass allow_incomplete_blind to proceed."
            )

    kept = [record for record in records if record["label"] != PARSE_ERROR]
    skipped = [record for record in records if record["label"] == PARSE_ERROR]

    if not dry_run:
        _write(conn, header, kept)

    draw_size = conn.execute("SELECT count(*) FROM samples").fetchone()[0]
    return {
        "run_id": run_id,
        "model_id": header["model_id"],
        "prompt_version": header["prompt_version"],
        "renderer_version": header["renderer_version"],
        "imported": len(kept),
        "skipped_parse_error": len(skipped),
        "skipped_sample_ids": sorted(record["sample_id"] for record in skipped),
        "draw_size": draw_size,
        # The phase-2 denominator for this run: the draw minus what the
        # instrument failed to parse. Reported per run because each judge has
        # its own failure set, so each has its own effective n.
        "phase2_denominator": len(kept),
        "uncovered": draw_size - len(records),
        "label_counts": dict(Counter(record["label"] for record in kept).most_common()),
    }
