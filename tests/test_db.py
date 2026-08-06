import json
import sqlite3

import pytest

from h1 import __version__
from h1.db import connect, load_sample


def _sample_file(tmp_path, n=5):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "sample.jsonl"
    lines = [json.dumps({"record_type": "header", "seed": 20260805})]
    for i in range(n):
        lines.append(
            json.dumps(
                {
                    "record_type": "sample",
                    "sample_id": f"s{i}",
                    "conversation_hash": f"h{i}",
                    "conversation": [{"role": "user", "content": f"msg {i}"}],
                    "n_turns": 1,
                    "primary_task_id": "101",
                    "primary_task_statement": "Debug software.",
                    "gwa_id": "4.A.3.b.1",
                    "gwa_name": "Interacting With Computers",
                    "n_matched_tasks": 1,
                    "draw_order": i,
                    "model": "m",
                    "timestamp": "2024-01-01",
                    "toxic": False,
                    "redacted": False,
                }
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_connect_creates_all_tables(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    names = {
        r["name"]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {
        "samples",
        "run_config",
        "assignments",
        "judgments",
        "classifier_runs",
        "classifier_labels",
    } <= names


def _add_run(conn, run_id, model_id="claude-opus-5"):
    conn.execute(
        "INSERT INTO classifier_runs (run_id, model_id, prompt_version,"
        " renderer_version, draw_sha256, imported_at)"
        " VALUES (?, ?, 'aei-f3', 'r1', 'deadbeef', '2026-08-06T00:00:00Z')",
        (run_id, model_id),
    )


def test_several_judge_runs_can_label_the_same_sample(tmp_path):
    # The point of the (sample_id, run_id) key: judge-vs-judge agreement is a
    # question the corpus can answer for the price of a second run, and the
    # original single-column key foreclosed it.
    conn = connect(tmp_path / "r.sqlite")
    _add_run(conn, "run1", "claude-opus-5")
    _add_run(conn, "run2", "claude-sonnet-5")
    conn.executemany(
        "INSERT INTO classifier_labels (sample_id, run_id, label) VALUES (?, ?, ?)",
        [("s0", "run1", "Directive"), ("s0", "run2", "Learning")],
    )

    rows = conn.execute(
        "SELECT r.model_id, l.label FROM classifier_labels l"
        " JOIN classifier_runs r USING (run_id)"
        " WHERE l.sample_id = 's0' ORDER BY r.model_id"
    ).fetchall()
    assert [(r["model_id"], r["label"]) for r in rows] == [
        ("claude-opus-5", "Directive"),
        ("claude-sonnet-5", "Learning"),
    ]


def test_one_label_per_sample_per_run(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    _add_run(conn, "run1")
    conn.execute(
        "INSERT INTO classifier_labels (sample_id, run_id, label) VALUES ('s0', 'run1', 'Directive')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO classifier_labels (sample_id, run_id, label)"
            " VALUES ('s0', 'run1', 'Learning')"
        )


def test_a_label_cannot_exist_without_its_run(tmp_path):
    # No label without the instrument that produced it: a model_id alone cannot
    # distinguish two runs of one model at different prompt versions, so the
    # provenance row is what makes several judges analyzable rather than merely
    # storable.
    conn = connect(tmp_path / "r.sqlite")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO classifier_labels (sample_id, run_id, label)"
            " VALUES ('s0', 'no-such-run', 'Directive')"
        )


def test_load_sample_inserts_only_the_live_batch(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=5), batch_size=3)
    assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 3
    orders = [r[0] for r in conn.execute("SELECT draw_order FROM samples ORDER BY draw_order")]
    assert orders == [0, 1, 2]


def test_load_sample_records_provenance_in_run_config(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path), batch_size=3)
    cfg = dict(conn.execute("SELECT key, value FROM run_config"))
    assert cfg["batch_size"] == "3"
    assert cfg["harness_version"] == __version__
    assert len(cfg["sample_sha256"]) == 64


def test_load_sample_returns_the_header(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    header = load_sample(conn, _sample_file(tmp_path), batch_size=3)
    assert header["seed"] == 20260805


def test_load_sample_is_idempotent(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    path = _sample_file(tmp_path)
    load_sample(conn, path, batch_size=3)
    load_sample(conn, path, batch_size=3)
    assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 3


def test_load_sample_refuses_a_different_sample_file(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=5), batch_size=3)
    other = _sample_file(tmp_path / "other", n=4)
    with pytest.raises(ValueError, match="different sample file"):
        load_sample(conn, other, batch_size=3)


def test_conversation_round_trips(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path), batch_size=1)
    row = conn.execute("SELECT conversation_json FROM samples").fetchone()
    assert json.loads(row["conversation_json"]) == [{"role": "user", "content": "msg 0"}]


def _scrambled_sample_file(tmp_path):
    """A sample file whose file order does NOT match draw_order.

    Distinct from `_sample_file`, which always emits records in ascending
    draw_order, so it cannot tell "sorted by draw_order" apart from a bug
    that just slices the first batch_size records in file order. This
    fixture emits draw_order 4, 1, 3, 0, 2 in that file order, so a
    file-order slice of batch_size=3 would select {4, 1, 3} while a correct
    draw_order sort selects {0, 1, 2}.
    """
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "scrambled.jsonl"
    lines = [json.dumps({"record_type": "header", "seed": 1})]
    for draw_order in (4, 1, 3, 0, 2):
        lines.append(
            json.dumps(
                {
                    "record_type": "sample",
                    "sample_id": f"s{draw_order}",
                    "conversation_hash": f"h{draw_order}",
                    "conversation": [{"role": "user", "content": f"msg {draw_order}"}],
                    "n_turns": 1,
                    "primary_task_id": "101",
                    "primary_task_statement": "Debug software.",
                    "gwa_id": "4.A.3.b.1",
                    "gwa_name": "Interacting With Computers",
                    "n_matched_tasks": 1,
                    "draw_order": draw_order,
                    "model": "m",
                    "timestamp": "2024-01-01",
                    "toxic": False,
                    "redacted": False,
                }
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_load_sample_selects_by_draw_order_not_file_order(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _scrambled_sample_file(tmp_path), batch_size=3)
    orders = [
        r[0] for r in conn.execute("SELECT draw_order FROM samples ORDER BY draw_order")
    ]
    assert orders == [0, 1, 2]


def test_load_sample_refuses_a_different_batch_size(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    path = _sample_file(tmp_path, n=5)
    load_sample(conn, path, batch_size=5)
    with pytest.raises(ValueError, match="batch_size"):
        load_sample(conn, path, batch_size=3)
    # the rejected call must not have mutated the store
    assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 5
    cfg = dict(conn.execute("SELECT key, value FROM run_config"))
    assert cfg["batch_size"] == "5"
    assert cfg["n_samples_loaded"] == "5"


def test_load_sample_over_request_records_actual_rows_loaded(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=5), batch_size=1000)
    assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 5
    cfg = dict(conn.execute("SELECT key, value FROM run_config"))
    assert cfg["batch_size"] == "1000"
    assert cfg["n_samples_loaded"] == "5"


def test_load_sample_same_file_same_batch_size_reload_still_succeeds(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    path = _sample_file(tmp_path, n=5)
    load_sample(conn, path, batch_size=3)
    load_sample(conn, path, batch_size=3)
    assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 3
    cfg = dict(conn.execute("SELECT key, value FROM run_config"))
    assert cfg["batch_size"] == "3"
    assert cfg["n_samples_loaded"] == "3"


from h1.db import ensure_assignments, next_sample, progress


def _loaded(tmp_path, n=5, batch=5):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=n), batch_size=batch)
    return conn


def test_assignments_cover_the_live_batch(tmp_path):
    conn = _loaded(tmp_path)
    ensure_assignments(conn, "alice", "blind")
    n = conn.execute(
        "SELECT count(*) FROM assignments WHERE rater_id='alice' AND phase='blind'"
    ).fetchone()[0]
    assert n == 5


def test_each_rater_gets_a_different_order(tmp_path):
    conn = _loaded(tmp_path, n=30, batch=30)
    ensure_assignments(conn, "alice", "blind")
    ensure_assignments(conn, "bob", "blind")
    alice = [
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE rater_id='alice' ORDER BY display_order"
        )
    ]
    bob = [
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE rater_id='bob' ORDER BY display_order"
        )
    ]
    assert sorted(alice) == sorted(bob)
    assert alice != bob


def test_assignments_are_stable_across_calls(tmp_path):
    conn = _loaded(tmp_path, n=30, batch=30)
    ensure_assignments(conn, "alice", "blind")
    first = [
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE rater_id='alice' ORDER BY display_order"
        )
    ]
    ensure_assignments(conn, "alice", "blind")
    second = [
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE rater_id='alice' ORDER BY display_order"
        )
    ]
    assert first == second


def test_next_sample_follows_display_order(tmp_path):
    conn = _loaded(tmp_path)
    ensure_assignments(conn, "alice", "blind")
    expected = conn.execute(
        "SELECT sample_id FROM assignments WHERE rater_id='alice' ORDER BY display_order"
    ).fetchone()[0]
    assert next_sample(conn, "alice", "blind")["sample_id"] == expected


def test_next_sample_returns_none_when_finished(tmp_path):
    conn = _loaded(tmp_path, n=1, batch=1)
    ensure_assignments(conn, "alice", "blind")
    sid = next_sample(conn, "alice", "blind")["sample_id"]
    conn.execute(
        "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
        " started_at, submitted_at, harness_version)"
        " VALUES ('alice', ?, 'blind', 'Learning', 'high', 't', 't', 'v')",
        (sid,),
    )
    conn.commit()
    assert next_sample(conn, "alice", "blind") is None


def test_progress_counts_distinct_judged_samples(tmp_path):
    conn = _loaded(tmp_path, n=3, batch=3)
    ensure_assignments(conn, "alice", "blind")
    sid = next_sample(conn, "alice", "blind")["sample_id"]
    for _ in range(2):  # a revision must not double-count
        conn.execute(
            "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
            " started_at, submitted_at, harness_version)"
            " VALUES ('alice', ?, 'blind', 'Learning', 'high', 't', 't', 'v')",
            (sid,),
        )
    conn.commit()
    assert progress(conn, "alice", "blind") == (1, 3)
