import json

import pytest
from fastapi.testclient import TestClient

from h1.app import create_app
from h1.db import connect, load_sample


def _sample_file(tmp_path, n=3):
    path = tmp_path / "sample.jsonl"
    lines = [json.dumps({"record_type": "header", "seed": 1})]
    for i in range(n):
        lines.append(
            json.dumps(
                {
                    "record_type": "sample",
                    "sample_id": f"s{i}",
                    "conversation_hash": f"h{i}",
                    "conversation": [
                        {"role": "user", "content": f"please write **bold** code {i}"},
                        {"role": "assistant", "content": "```python\nx = 1\n```"},
                    ],
                    "n_turns": 2,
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


@pytest.fixture
def client(tmp_path):
    db = tmp_path / "r.sqlite"
    conn = connect(db)
    load_sample(conn, _sample_file(tmp_path), batch_size=3)
    conn.execute(
        "INSERT INTO classifier_labels (sample_id, label, model_id, prompt_version, run_id)"
        " VALUES ('s0', 'Feedback Loop', 'claude-opus-5', 'aei-f3', 'run1')"
    )
    conn.execute(
        "INSERT INTO classifier_labels (sample_id, label, model_id, prompt_version, run_id)"
        " VALUES ('s1', 'Feedback Loop', 'claude-opus-5', 'aei-f3', 'run1')"
    )
    conn.execute(
        "INSERT INTO classifier_labels (sample_id, label, model_id, prompt_version, run_id)"
        " VALUES ('s2', 'Feedback Loop', 'claude-opus-5', 'aei-f3', 'run1')"
    )
    conn.commit()
    conn.close()
    return TestClient(create_app(db))


def test_blind_screen_offers_all_six_answers(client):
    body = client.get("/rate/alice").text
    for label in ("Directive", "Feedback Loop", "Task Iteration", "Learning", "Validation", "None"):
        assert f'value="{label}"' in body


def test_blind_screen_never_leaks_the_classifier_label(client):
    # Every sample's classifier label is "Feedback Loop", so a leak would show
    # up as extra occurrences beyond the two the radio option contributes
    # (the value attribute and the visible <strong> text).
    body = client.get("/rate/alice").text
    assert body.count("Feedback Loop") == 2
    assert "claude-opus-5" not in body
    assert "aei-f3" not in body
    assert "run1" not in body
    assert "classifier" not in body.lower()


def test_blind_screen_renders_the_transcript(client):
    body = client.get("/rate/alice").text
    assert "please write" in body
    assert "<strong>bold</strong>" in body
    assert "x = 1" in body


def test_blind_screen_hides_the_onet_task(client):
    # The classifier sees only the conversation; showing the task would give
    # the rater information the classifier lacks.
    body = client.get("/rate/alice").text
    assert "Debug software" not in body
    assert "Interacting With Computers" not in body


def test_submitting_advances_to_the_next_sample(client):
    first = client.get("/rate/alice").text
    sid = first.split('name="sample_id" value="')[1].split('"')[0]
    client.post(
        f"/rate/alice/{sid}",
        data={"label": "Learning", "confidence": "high", "note": "", "started_at": "t0"},
        follow_redirects=False,
    )
    second = client.get("/rate/alice").text
    assert f'value="{sid}"' not in second


def test_alices_judgments_do_not_advance_or_leak_to_bob(client):
    from h1.db import connect as _connect
    from h1.db import progress

    first = client.get("/rate/alice").text
    sid = first.split('name="sample_id" value="')[1].split('"')[0]
    client.post(
        f"/rate/alice/{sid}",
        data={"label": "Learning", "confidence": "high", "note": "", "started_at": "t0"},
        follow_redirects=False,
    )

    conn = _connect(client.app.state.db_path)
    assert progress(conn, "alice", "blind") == (1, 3)
    assert progress(conn, "bob", "blind") == (0, 0)  # bob has not started

    bob_body = client.get("/rate/bob").text
    assert progress(_connect(client.app.state.db_path), "bob", "blind") == (0, 3)
    # bob's queue still contains the sample alice already judged
    bob_ids = {
        r[0]
        for r in _connect(client.app.state.db_path).execute(
            "SELECT sample_id FROM assignments WHERE rater_id='bob'"
        )
    }
    assert sid in bob_ids
    assert "0 / 3" in bob_body


def test_rejects_an_invalid_label(client):
    r = client.post(
        "/rate/alice/s0",
        data={"label": "Directive ", "confidence": "high", "note": "", "started_at": "t0"},
    )
    assert r.status_code == 422


def test_rejects_an_invalid_confidence(client):
    r = client.post(
        "/rate/alice/s0",
        data={"label": "Directive", "confidence": "certain", "note": "", "started_at": "t0"},
    )
    assert r.status_code == 422


def test_cannot_rate_records_a_reason_and_no_label(client):
    client.post(
        "/rate/alice/s0",
        data={"unratable_reason": "corrupted transcript", "started_at": "t0"},
        follow_redirects=False,
    )
    conn = connect(client.app.state.db_path)
    row = conn.execute("SELECT * FROM judgments WHERE sample_id='s0'").fetchone()
    assert row["label"] is None
    assert row["unratable_reason"] == "corrupted transcript"


def test_revisions_append_rather_than_overwrite(client):
    for label in ("Learning", "Validation"):
        client.post(
            "/rate/alice/s0",
            data={"label": label, "confidence": "low", "note": "", "started_at": "t0"},
            follow_redirects=False,
        )
    conn = connect(client.app.state.db_path)
    rows = conn.execute(
        "SELECT label FROM judgments WHERE sample_id='s0' ORDER BY judgment_id"
    ).fetchall()
    assert [r["label"] for r in rows] == ["Learning", "Validation"]


def test_done_screen_when_everything_is_judged(client):
    for sid in ("s0", "s1", "s2"):
        client.post(
            f"/rate/alice/{sid}",
            data={"label": "Learning", "confidence": "high", "note": "", "started_at": "t0"},
            follow_redirects=False,
        )
    assert "complete" in client.get("/rate/alice").text.lower()
