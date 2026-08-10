"""Bring a live rating store up to the schema the reveal phase needs.

`out/ratings.sqlite` was created on 2026-08-07 from a checkout predating the
classifier spec's section 8.3 change, so its `classifier_labels` is the
single-judge shape: `sample_id` alone as primary key, provenance columns on the
label row, no foreign key. `db.SCHEMA` uses `CREATE TABLE IF NOT EXISTS`, so
opening that store with current code created the empty `classifier_runs` table
beside it and left the stale table untouched -- the mismatch is silent until an
import fails or, worse, until a second judge's labels have nowhere to go.

Rebuilding is free only while no labels exist, which is why this runs before
the first classifier import rather than after it. The table is dropped and
`db.SCHEMA` re-applied, so the canonical definition stays in one place; a
non-empty table is refused outright, because at that point this is a migration
over real labels and needs a copy step someone has thought about.

The rater cleanup is here for the same reason: it is only cheap while the
stray rater has no judgments. `image_url` is not a rater -- a request to
`/rate/image_url` created 296 assignment rows through `ensure_assignments`
before anyone noticed.

    uv run python scripts/prepare_reveal_store.py out/ratings.sqlite \
        --drop-rater image_url

Idempotent: a second run reports both steps as already done and writes nothing.
"""

import argparse
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from h1 import db  # noqa: E402

CANONICAL_LABEL_COLUMNS = ("sample_id", "run_id", "label")


def label_table_columns(conn: sqlite3.Connection) -> tuple[str, ...]:
    return tuple(r[1] for r in conn.execute("PRAGMA table_info(classifier_labels)"))


def rebuild_classifier_labels(conn: sqlite3.Connection, dry_run: bool) -> str:
    """Drop the stale single-judge table and let db.SCHEMA recreate it."""
    columns = label_table_columns(conn)
    if columns == CANONICAL_LABEL_COLUMNS:
        return "classifier_labels: already the (sample_id, run_id) shape, nothing to do"

    rows = conn.execute("SELECT count(*) FROM classifier_labels").fetchone()[0]
    if rows:
        raise SystemExit(
            f"refusing to rebuild: classifier_labels holds {rows} rows. "
            "This script only handles the free case (an empty table); with "
            "labels present the rebuild needs a copy step, and which run_id "
            "each pre-existing row belongs to is a question this script "
            "cannot answer."
        )

    if dry_run:
        return f"classifier_labels: would drop {columns} and recreate from db.SCHEMA"

    # Not inside the executescript below: executescript commits any open
    # transaction, so the drop and the recreate are issued as one script to
    # keep the window where the table is absent from spanning a commit.
    conn.executescript("DROP TABLE classifier_labels;\n" + db.SCHEMA)
    conn.commit()
    after = label_table_columns(conn)
    if after != CANONICAL_LABEL_COLUMNS:
        raise SystemExit(f"rebuild produced unexpected columns: {after}")
    return f"classifier_labels: rebuilt {columns} -> {after}"


def drop_rater(conn: sqlite3.Connection, rater_id: str, dry_run: bool) -> str:
    """Remove a stray rater's assignments. Refuses one that has judged."""
    judged = conn.execute(
        "SELECT count(*) FROM judgments WHERE rater_id = ?", (rater_id,)
    ).fetchone()[0]
    if judged:
        raise SystemExit(
            f"refusing to drop rater {rater_id!r}: it has {judged} judgments. "
            "Judgments are the study's evidence and this script does not "
            "delete them."
        )

    assigned = conn.execute(
        "SELECT count(*) FROM assignments WHERE rater_id = ?", (rater_id,)
    ).fetchone()[0]
    if not assigned:
        return f"rater {rater_id!r}: no assignments, nothing to do"
    if dry_run:
        return f"rater {rater_id!r}: would delete {assigned} assignment rows"

    conn.execute("DELETE FROM assignments WHERE rater_id = ?", (rater_id,))
    conn.commit()
    return f"rater {rater_id!r}: deleted {assigned} assignment rows"


def census(conn: sqlite3.Connection) -> dict:
    """The counts that must survive both steps unchanged."""
    return {
        "samples": conn.execute("SELECT count(*) FROM samples").fetchone()[0],
        "run_config": conn.execute("SELECT count(*) FROM run_config").fetchone()[0],
        "judgments": conn.execute("SELECT count(*) FROM judgments").fetchone()[0],
        "judgments_by_rater": dict(
            conn.execute("SELECT rater_id, count(*) FROM judgments GROUP BY 1")
        ),
        "assignments_by_rater": dict(
            conn.execute("SELECT rater_id, count(*) FROM assignments GROUP BY 1")
        ),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("database", type=Path)
    ap.add_argument(
        "--drop-rater",
        action="append",
        default=[],
        metavar="RATER_ID",
        help="remove this rater's assignments; refused if it has judgments",
    )
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument(
        "--no-backup",
        action="store_true",
        help="skip the timestamped copy taken before any write",
    )
    args = ap.parse_args(argv)

    if not args.database.exists():
        raise SystemExit(f"no such database: {args.database}")

    conn = db.connect(args.database)
    before = census(conn)

    if not args.dry_run and not args.no_backup:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup = args.database.with_suffix(f".pre-reveal-{stamp}.sqlite")
        conn.close()
        shutil.copy2(args.database, backup)
        conn = db.connect(args.database)
        print(f"backup: {backup}")

    print(rebuild_classifier_labels(conn, args.dry_run))
    for rater_id in args.drop_rater:
        print(drop_rater(conn, rater_id, args.dry_run))

    after = census(conn)
    for key in ("samples", "run_config", "judgments", "judgments_by_rater"):
        if before[key] != after[key]:
            raise SystemExit(f"{key} changed: {before[key]} -> {after[key]}")
    if conn.execute("PRAGMA foreign_key_check").fetchall():
        raise SystemExit("foreign_key_check reported violations")
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise SystemExit("integrity_check failed")

    print(f"judgments intact: {after['judgments_by_rater']}")
    print(f"assignments now: {after['assignments_by_rater']}")
    print("integrity_check ok, foreign_key_check clean")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
