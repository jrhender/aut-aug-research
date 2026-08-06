import json

from fastapi.testclient import TestClient

from h1.analysis import agreement_report
from h1.app import create_app
from h1.db import connect, load_sample
from h1.export import write_inspect_dataset, write_ratings_csv
from h1.onet import Crosswalk
from h1.sampler import build_rows, draw, project_conversation, write_sample


def test_sampler_to_harness_to_export(tmp_path):
    cw = Crosswalk(
        task_to_gwa={"101": "4.A.3.b.1", "102": "4.A.2.b.2"},
        gwa_names={"4.A.3.b.1": "Computers", "4.A.2.b.2": "Creativity"},
        task_statements={"101": "Debug software.", "102": "Write copy."},
    )
    task_ids = ["101", "101", "101", "102", "102", "102"]
    records = [
        {
            "conversation_hash": f"h{i}",
            "turn": 2,
            "model": "m",
            "timestamp": "2024-01-01",
            "toxic": False,
            "redacted": False,
            "matched_tasks_filtered": [{"task_id": tid, "task_text": "t"}],
        }
        for i, tid in enumerate(task_ids)
    ]

    rows, stats = build_rows(records, cw, shard="s0.parquet")
    assert stats["mapped"] == 6
    selected = draw(rows, per_stratum=2, seed=20260805)
    # stand in for pass 2, which needs the real parquet
    for row in selected:
        row["sample_id"] = f"s{row['draw_order']}"
        row["conversation"] = project_conversation(
            [{"role": "user", "content": f"q{row['draw_order']}", "hashed_ip": "x"}]
        )
    sample_path = tmp_path / "sample.jsonl"
    write_sample(sample_path, selected, header={"seed": 20260805})

    db = tmp_path / "r.sqlite"
    conn = connect(db)
    load_sample(conn, sample_path, batch_size=4)
    conn.close()

    client = TestClient(create_app(db))
    for rater, label in (("alice", "Learning"), ("bob", "Learning")):
        for _ in range(4):
            body = client.get(f"/rate/{rater}").text
            sid = body.split('name="sample_id" value="')[1].split('"')[0]
            client.post(
                f"/rate/{rater}/{sid}",
                data={"label": label, "confidence": "high", "note": "", "started_at": "t0"},
                follow_redirects=False,
            )
        assert "complete" in client.get(f"/rate/{rater}").text.lower()

    conn = connect(db)
    report = agreement_report(conn, "alice", "bob")
    assert report["n"] == 4
    assert report["raw_agreement"] == 1.0

    write_ratings_csv(conn, tmp_path / "ratings.csv")
    write_inspect_dataset(conn, tmp_path / "inspect.jsonl", rater_id="alice")
    records = [
        json.loads(line)
        for line in (tmp_path / "inspect.jsonl").read_text().splitlines()
    ]
    assert len(records) == 4
    assert all(r["target"] == "Learning" for r in records)
