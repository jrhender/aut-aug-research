"""SQLite store for the rating harness."""

import hashlib
import json
import random
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import h1

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    sample_id              TEXT PRIMARY KEY,
    conversation_hash      TEXT NOT NULL,
    conversation_json      TEXT NOT NULL,
    n_turns                INTEGER NOT NULL,
    primary_task_id        TEXT,
    primary_task_statement TEXT,
    gwa_id                 TEXT NOT NULL,
    gwa_name               TEXT NOT NULL,
    n_matched_tasks        INTEGER NOT NULL,
    draw_order             INTEGER NOT NULL UNIQUE,
    model                  TEXT,
    timestamp              TEXT,
    toxic                  INTEGER,
    redacted               INTEGER
);

CREATE TABLE IF NOT EXISTS run_config (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assignments (
    rater_id      TEXT NOT NULL,
    sample_id     TEXT NOT NULL,
    phase         TEXT NOT NULL,
    display_order INTEGER NOT NULL,
    PRIMARY KEY (rater_id, sample_id, phase)
);

CREATE TABLE IF NOT EXISTS judgments (
    judgment_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    rater_id         TEXT NOT NULL,
    sample_id        TEXT NOT NULL,
    phase            TEXT NOT NULL,
    label            TEXT,
    confidence       TEXT,
    adequacy         INTEGER,
    note             TEXT,
    unratable_reason TEXT,
    started_at       TEXT NOT NULL,
    submitted_at     TEXT NOT NULL,
    harness_version  TEXT NOT NULL
);

-- One row per classifier run. Provenance lives here rather than on each label
-- because it is a property of the run: a bare model_id on the label row cannot
-- distinguish two runs of the same model at different prompt versions.
CREATE TABLE IF NOT EXISTS classifier_runs (
    run_id           TEXT PRIMARY KEY,
    model_id         TEXT NOT NULL,
    prompt_version   TEXT NOT NULL,
    renderer_version TEXT NOT NULL,
    draw_sha256      TEXT NOT NULL,
    model_params     TEXT,
    inspect_version  TEXT,
    h1_version       TEXT,
    imported_at      TEXT NOT NULL
);

-- Keyed by (sample_id, run_id) so several judge models can be stored and
-- compared in one database. Phase 2 shows one label, so the revealed run is
-- named by run_config['reveal_run_id'] and is immutable once set; the phase-2
-- gate is evaluated against that run alone. The foreign key -- enforced,
-- `connect` sets PRAGMA foreign_keys -- is what makes several judges
-- *analyzable* rather than merely storable: no label without its instrument.
CREATE TABLE IF NOT EXISTS classifier_labels (
    sample_id TEXT NOT NULL,
    run_id    TEXT NOT NULL REFERENCES classifier_runs(run_id),
    label     TEXT NOT NULL,
    PRIMARY KEY (sample_id, run_id)
);
"""

_SAMPLE_COLUMNS = (
    "sample_id",
    "conversation_hash",
    "conversation_json",
    "n_turns",
    "primary_task_id",
    "primary_task_statement",
    "gwa_id",
    "gwa_name",
    "n_matched_tasks",
    "draw_order",
    "model",
    "timestamp",
    "toxic",
    "redacted",
)


def connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def load_sample(conn: sqlite3.Connection, sample_path: Path, batch_size: int) -> dict:
    """Load the first batch_size samples by draw_order into the store.

    Idempotent for the same file. Refuses a different file, so a store can
    never mix draws.
    """
    sample_path = Path(sample_path)
    digest = hashlib.sha256(sample_path.read_bytes()).hexdigest()
    existing = dict(conn.execute("SELECT key, value FROM run_config"))
    if existing.get("sample_sha256") not in (None, digest):
        raise ValueError(
            "this store was loaded from a different sample file; use a new database"
        )
    if existing.get("batch_size") not in (None, str(batch_size)):
        raise ValueError(
            "this store was loaded with a different batch_size "
            f"({existing['batch_size']} != {batch_size}); batch_size is fixed "
            "for the life of a database, use a new database to load a larger batch"
        )

    records = [json.loads(line) for line in sample_path.read_text().splitlines() if line]
    header = next(r for r in records if r["record_type"] == "header")
    samples = sorted(
        (r for r in records if r["record_type"] == "sample"),
        key=lambda r: r["draw_order"],
    )[:batch_size]

    conn.executemany(
        f"INSERT OR REPLACE INTO samples ({','.join(_SAMPLE_COLUMNS)}) "
        f"VALUES ({','.join('?' * len(_SAMPLE_COLUMNS))})",
        [
            (
                s["sample_id"],
                s["conversation_hash"],
                json.dumps(s["conversation"]),
                s["n_turns"],
                s["primary_task_id"],
                s["primary_task_statement"],
                s["gwa_id"],
                s["gwa_name"],
                s["n_matched_tasks"],
                s["draw_order"],
                s["model"],
                s["timestamp"],
                int(bool(s["toxic"])),
                int(bool(s["redacted"])),
            )
            for s in samples
        ],
    )
    conn.executemany(
        "INSERT OR REPLACE INTO run_config (key, value) VALUES (?, ?)",
        [
            ("batch_size", str(batch_size)),
            ("n_samples_loaded", str(len(samples))),
            ("sample_sha256", digest),
            ("harness_version", h1.__version__),
            ("loaded_at", datetime.now(UTC).isoformat()),
        ],
    )
    conn.commit()
    return header


def reveal_run_id(conn: sqlite3.Connection) -> str | None:
    """The run phase 2 reveals, or None if no choice has been registered."""
    row = conn.execute(
        "SELECT value FROM run_config WHERE key = 'reveal_run_id'"
    ).fetchone()
    return row[0] if row else None


def set_reveal_run(conn: sqlite3.Connection, run_id: str) -> str:
    """Register which classifier run phase 2 reveals. Immutable once set.

    Phase 2 shows the rater one label, so exactly one run backs a reveal
    sitting, and *which* one is a pre-registration decision rather than a
    configuration value. Choosing after seeing the labels would let the
    comparator be selected for a favourable adequacy number -- with several
    judges stored, that is a several-way garden of forking paths. Taking the
    choice off the table is the whole point, so a conflicting value is refused
    the way `load_sample` refuses a second draw, and re-registering the same
    run is a no-op rather than an error.

    The run must already be imported: `reveal_run_id` naming a run with no
    labels would fail every phase-2 gate at rating time, which is a discovery
    to make here and not with a rater waiting.
    """
    if not conn.execute(
        "SELECT 1 FROM classifier_runs WHERE run_id = ?", (run_id,)
    ).fetchone():
        raise ValueError(
            f"no classifier run {run_id!r} in this store; import its labels "
            "before registering it as the revealed run"
        )

    current = reveal_run_id(conn)
    if current is not None and current != run_id:
        raise ValueError(
            f"reveal_run_id is already {current!r} and is immutable; it is a "
            "pre-registration commitment, not a setting. Use a new database if "
            "the study is being re-run."
        )
    if current is None:
        conn.execute(
            "INSERT INTO run_config (key, value) VALUES ('reveal_run_id', ?)",
            (run_id,),
        )
        conn.commit()
    return run_id


def revealed_label(conn: sqlite3.Connection, sample_id: str) -> str | None:
    """The revealed run's label for this sample, or None if it has none.

    The `run_id` is resolved inside the statement rather than by the caller so
    that there is no code path through which a phase-2 screen can obtain some
    other stored judge's label: the query cannot express it.
    """
    row = conn.execute(
        "SELECT label FROM classifier_labels WHERE sample_id = ? AND run_id ="
        " (SELECT value FROM run_config WHERE key = 'reveal_run_id')",
        (sample_id,),
    ).fetchone()
    return row[0] if row else None


def ensure_assignments(conn: sqlite3.Connection, rater_id: str, phase: str) -> None:
    """Create this rater's shuffled order for the phase, once.

    The permutation is seeded per rater and phase so it is reproducible, and
    persisted so it survives restarts. Seeding on the phase as well as the
    rater is what gives sitting two a different order from sitting one, which
    spec §5.2 asks for against the re-read cost.

    **Phase 2 is assigned only over samples the revealed run labelled.** The
    §8 gate — refuse phase 2 for any sample lacking a row — is a property of
    the assignment set rather than a check at serving time, so a sample the
    revealed run failed to parse is never shown, and `progress` and the
    phase-2 denominator agree with each other by construction. A sample four
    other judges labelled is still excluded: the gate is evaluated against the
    revealed run alone.
    """
    existing = conn.execute(
        "SELECT count(*) FROM assignments WHERE rater_id = ? AND phase = ?",
        (rater_id, phase),
    ).fetchone()[0]
    if existing:
        return

    if phase == "reveal":
        run_id = reveal_run_id(conn)
        if run_id is None:
            raise ValueError(
                "run_config['reveal_run_id'] is not set, so there is no label "
                "to reveal; register the run first "
                "(h1-import-labels --set-reveal-run RUN_ID)"
            )
        sample_ids = [
            r[0]
            for r in conn.execute(
                "SELECT s.sample_id FROM samples s"
                " JOIN classifier_labels l ON l.sample_id = s.sample_id"
                " WHERE l.run_id = ? ORDER BY s.draw_order",
                (run_id,),
            )
        ]
        if not sample_ids:
            raise ValueError(
                f"the revealed run {run_id!r} has no labels in this store"
            )
    else:
        sample_ids = [
            r[0]
            for r in conn.execute("SELECT sample_id FROM samples ORDER BY draw_order")
        ]
    rng = random.Random(f"{rater_id}:{phase}")
    rng.shuffle(sample_ids)
    conn.executemany(
        "INSERT INTO assignments (rater_id, sample_id, phase, display_order)"
        " VALUES (?, ?, ?, ?)",
        [(rater_id, sid, phase, i) for i, sid in enumerate(sample_ids)],
    )
    conn.commit()


def next_sample(conn: sqlite3.Connection, rater_id: str, phase: str):
    """The first sample this rater has not yet judged in this phase."""
    return conn.execute(
        """
        SELECT s.* FROM assignments a
        JOIN samples s ON s.sample_id = a.sample_id
        WHERE a.rater_id = ? AND a.phase = ?
          AND NOT EXISTS (
              SELECT 1 FROM judgments j
              WHERE j.rater_id = a.rater_id
                AND j.sample_id = a.sample_id
                AND j.phase = a.phase
          )
        ORDER BY a.display_order
        LIMIT 1
        """,
        (rater_id, phase),
    ).fetchone()


def progress(conn: sqlite3.Connection, rater_id: str, phase: str) -> tuple[int, int]:
    judged = conn.execute(
        "SELECT count(DISTINCT sample_id) FROM judgments WHERE rater_id = ? AND phase = ?",
        (rater_id, phase),
    ).fetchone()[0]
    total = conn.execute(
        "SELECT count(*) FROM assignments WHERE rater_id = ? AND phase = ?",
        (rater_id, phase),
    ).fetchone()[0]
    return judged, total
