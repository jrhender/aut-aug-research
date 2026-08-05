import json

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
    assert {"samples", "run_config", "assignments", "judgments", "classifier_labels"} <= names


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
