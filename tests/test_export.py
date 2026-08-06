import csv
import json

from h1.db import connect, load_sample
from h1.export import latest_judgments, write_inspect_dataset, write_ratings_csv
from tests.test_db import _sample_file


def _conn(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=3), batch_size=3)
    return conn


def _judge(conn, rater, sid, label, conf="high"):
    conn.execute(
        "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
        " note, started_at, submitted_at, harness_version)"
        " VALUES (?, ?, 'blind', ?, ?, '', 't0', 't1', '0.1.0')",
        (rater, sid, label, conf),
    )
    conn.commit()


def test_latest_judgments_takes_the_most_recent_revision(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    _judge(conn, "alice", "s0", "Validation")
    rows = latest_judgments(conn)
    assert len(rows) == 1
    assert rows[0]["label"] == "Validation"


def test_latest_judgments_keeps_raters_separate(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    _judge(conn, "bob", "s0", "Directive")
    rows = latest_judgments(conn)
    assert {(r["rater_id"], r["label"]) for r in rows} == {
        ("alice", "Learning"),
        ("bob", "Directive"),
    }


def test_ratings_csv_carries_sample_covariates(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    out = tmp_path / "ratings.csv"
    write_ratings_csv(conn, out)
    rows = list(csv.DictReader(out.open()))
    assert rows[0]["gwa_id"] == "4.A.3.b.1"
    assert rows[0]["n_turns"] == "1"
    assert rows[0]["bucket"] == "augmentation"


def test_ratings_csv_carries_the_judgment_id(tmp_path):
    # The store is append-only and revisions are its point, so an exported row
    # needs a stable key back into `judgments` -- without it the CSV cannot be
    # rejoined to the revision trail it was derived from.
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    _judge(conn, "alice", "s0", "Validation")  # a revision
    out = tmp_path / "ratings.csv"
    write_ratings_csv(conn, out)
    rows = list(csv.DictReader(out.open()))
    assert len(rows) == 1
    latest = conn.execute(
        "SELECT max(judgment_id) FROM judgments WHERE rater_id = 'alice'"
    ).fetchone()[0]
    assert rows[0]["judgment_id"] == str(latest)
    assert rows[0]["label"] == "Validation"


def test_inspect_dataset_has_input_target_metadata(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    out = tmp_path / "inspect.jsonl"
    write_inspect_dataset(conn, out, rater_id="alice")
    records = [json.loads(line) for line in out.read_text().splitlines()]
    assert len(records) == 1
    assert records[0]["target"] == "Learning"
    assert records[0]["input"] == [{"role": "user", "content": "msg 0"}]
    assert records[0]["metadata"]["gwa_id"] == "4.A.3.b.1"


def test_inspect_dataset_skips_unrated_samples(tmp_path):
    conn = _conn(tmp_path)
    conn.execute(
        "INSERT INTO judgments (rater_id, sample_id, phase, unratable_reason,"
        " started_at, submitted_at, harness_version)"
        " VALUES ('alice', 's0', 'blind', 'corrupt', 't0', 't1', '0.1.0')"
    )
    conn.commit()
    out = tmp_path / "inspect.jsonl"
    write_inspect_dataset(conn, out, rater_id="alice")
    assert out.read_text() == ""
