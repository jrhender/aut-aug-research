import json

import pytest
from fastapi.testclient import TestClient
from markupsafe import escape

from h1.app import (
    NONE_GUIDANCE,
    PATTERN_DEFINITIONS,
    RATING_INSTRUCTIONS,
    create_app,
)
from h1.db import connect, load_sample
from h1.labels import PATTERNS

# Distinct per sample -- if `show` ever leaked a DIFFERENT sample's classifier
# label onto the page, this is what would let a test tell the difference
# (all three fixture samples previously shared "Feedback Loop", so that leak
# was invisible to the old assertions).
_CLASSIFIER_LABELS = {"s0": "Feedback Loop", "s1": "Directive", "s2": "Learning"}

# A second judge over the same samples, disagreeing on every one. The database
# holds several classifier runs (classifier spec section 8.3), and blinding is
# a claim about *every* stored run, not only the revealed one -- a page that
# withheld run1's label while leaking run2's would be just as contaminated.
# `None` is deliberately not used here: it appears in the rater-facing `None`
# guidance too, so the exact-count assertions below could not tell a leak from
# the instructions.
_CLASSIFIER_LABELS_RUN2 = {"s0": "Task Iteration", "s1": "Validation", "s2": "Feedback Loop"}

_RUNS = (
    ("run1", "claude-opus-5", _CLASSIFIER_LABELS),
    ("run2", "claude-sonnet-5", _CLASSIFIER_LABELS_RUN2),
)

# Every label string any stored run assigned. Between the two runs this is five
# of the six answers, each used exactly once, so "appears exactly twice on the
# page" below means "radio value plus visible text, and nowhere else".
_ALL_CLASSIFIER_LABELS = sorted(
    {*_CLASSIFIER_LABELS.values(), *_CLASSIFIER_LABELS_RUN2.values()}
)


def _sample_file(tmp_path, n=3, contents=None):
    path = tmp_path / "sample.jsonl"
    lines = [json.dumps({"record_type": "header", "seed": 1})]
    for i in range(n):
        conversation = (
            contents[i]
            if contents is not None
            else [
                {"role": "user", "content": f"please write **bold** code {i}"},
                {"role": "assistant", "content": "```python\nx = 1\n```"},
            ]
        )
        lines.append(
            json.dumps(
                {
                    "record_type": "sample",
                    "sample_id": f"s{i}",
                    "conversation_hash": f"h{i}",
                    "conversation": conversation,
                    "n_turns": len(conversation),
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


def _make_client(tmp_path, contents=None):
    db = tmp_path / "r.sqlite"
    conn = connect(db)
    load_sample(conn, _sample_file(tmp_path, contents=contents), batch_size=3)
    for run_id, model_id, labels in _RUNS:
        conn.execute(
            "INSERT INTO classifier_runs (run_id, model_id, prompt_version,"
            " renderer_version, draw_sha256, imported_at)"
            " VALUES (?, ?, 'aei-f3', 'r1', 'deadbeef', '2026-08-06T00:00:00Z')",
            (run_id, model_id),
        )
        for sample_id, label in labels.items():
            conn.execute(
                "INSERT INTO classifier_labels (sample_id, run_id, label) VALUES (?, ?, ?)",
                (sample_id, run_id, label),
            )
    conn.execute("INSERT INTO run_config (key, value) VALUES ('reveal_run_id', 'run1')")
    conn.commit()
    conn.close()
    return TestClient(create_app(db))


@pytest.fixture
def client(tmp_path):
    return _make_client(tmp_path)


def test_blind_screen_offers_all_six_answers(client):
    body = client.get("/rate/alice").text
    for label in ("Directive", "Feedback Loop", "Task Iteration", "Learning", "Validation", "None"):
        assert f'value="{label}"' in body


def test_blind_screen_never_leaks_the_classifier_label(client):
    r = client.get("/rate/alice")
    body = r.text
    shown = body.split('name="sample_id" value="')[1].split('"')[0]

    # Each classifier label is also one of the six permitted answers, so it
    # legitimately appears exactly twice in the decision panel: once as the
    # radio `value` attribute and once as the visible <strong> text. Any leak
    # -- the shown sample's label, another sample's, or another *run's* -- would
    # be a third.
    for label in _ALL_CLASSIFIER_LABELS:
        assert body.count(label) == 2, f"label {label!r} appears elsewhere"

    # Stronger: outside the decision panel (which is the only place the answer
    # vocabulary belongs), no classifier label may appear at all. This is what
    # catches a leak into the transcript, the title, or the progress line.
    outside_panel = body.split('<aside id="decision">')[0]
    for label in _ALL_CLASSIFIER_LABELS:
        assert label not in outside_panel

    for run_id, model_id, _labels in _RUNS:
        assert model_id not in body
        assert run_id not in body
    assert "aei-f3" not in body
    assert "classifier" not in body.lower()

    # Headers are part of the response too, and a cookie would let state ride
    # along between samples.
    headers = " ".join(f"{k}: {v}" for k, v in r.headers.items())
    assert "set-cookie" not in headers.lower()
    probes = (
        *_ALL_CLASSIFIER_LABELS,
        *(model_id for _run, model_id, _labels in _RUNS),
        *(run_id for run_id, _model, _labels in _RUNS),
        "aei-f3",
        "classifier",
    )
    for probe in probes:
        assert probe.lower() not in headers.lower()
    assert shown in _CLASSIFIER_LABELS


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
    client.get("/rate/alice")  # creates alice's assignments
    r = client.post(
        "/rate/alice/s0",
        data={"label": "Directive ", "confidence": "high", "note": "", "started_at": "t0"},
    )
    assert r.status_code == 422


def test_rejects_an_invalid_confidence(client):
    client.get("/rate/alice")  # creates alice's assignments
    r = client.post(
        "/rate/alice/s0",
        data={"label": "Directive", "confidence": "certain", "note": "", "started_at": "t0"},
    )
    assert r.status_code == 422


def test_cannot_rate_records_a_reason_and_no_label(client):
    client.get("/rate/alice")  # creates alice's assignments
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
    client.get("/rate/alice")  # creates alice's assignments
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
    client.get("/rate/alice")  # creates alice's assignments
    for sid in ("s0", "s1", "s2"):
        client.post(
            f"/rate/alice/{sid}",
            data={"label": "Learning", "confidence": "high", "note": "", "started_at": "t0"},
            follow_redirects=False,
        )
    assert "complete" in client.get("/rate/alice").text.lower()


_HOSTILE = [
    {"role": "user", "content": "here is my page: <script>alert(1)</script> and **bold**"},
    {
        "role": "assistant",
        "content": (
            "<style>body{display:none}</style>\n\n"
            "<img src=x onerror=alert(1)>\n\n"
            "```python\nx = 1\n```"
        ),
    },
]


def test_raw_html_in_a_transcript_is_escaped_not_rendered(tmp_path):
    # Transcripts are arbitrary public user text rendered with `| safe`. A
    # <style> block could hide or restyle the decision panel and a <script>
    # could rewrite the radios or auto-submit, corrupting a judgment without
    # the rater seeing anything wrong -- and phase 2 renders the classifier's
    # own label into this same DOM, so blinding must not depend on transcripts
    # being well behaved.
    client = _make_client(tmp_path, contents=[_HOSTILE] * 3)
    body = client.get("/rate/alice").text

    for raw in ("<script>", "</script>", "<style>", "</style>", "<img src=x onerror=alert(1)>"):
        assert raw not in body, f"raw {raw!r} reached the page"
    for escaped in (
        "&lt;script&gt;alert(1)&lt;/script&gt;",
        "&lt;style&gt;body{display:none}&lt;/style&gt;",
        "&lt;img src=x onerror=alert(1)&gt;",
    ):
        assert escaped in body, f"expected {escaped!r} in the page"

    # ...while markdown and fenced code still render.
    assert "<strong>bold</strong>" in body
    assert "x = 1" in body


_PLAIN_MULTILINE = [
    {
        "role": "user",
        "content": "func main() {\n\tx := 1\n\ty := 2\n}",
    },
]


def test_single_newlines_survive_as_line_breaks():
    # commonmark's default soft break collapses to a space in the browser, so
    # 36% of the frozen draw (108/296 with a >=10-line plain-text block, worst
    # case 405 lines of unfenced Go) reached the rater as one run-on
    # paragraph. The rater is asked to judge how the human STRUCTURES their
    # requests while the classifier sees the raw newline-preserved string, so
    # this is instrument fidelity, not cosmetics.
    from h1.app import _render_turns

    html = _render_turns(json.dumps(_PLAIN_MULTILINE))[0]["html"]
    assert html.count("<br") == 3
    # ...and it is still a single paragraph of escaped text, not raw HTML.
    assert "func main() {" in html


def test_the_verbatim_instrument_text_reaches_the_screen(client):
    # PATTERN_DEFINITIONS is keyed by pattern name and Jinja renders a missing
    # key as empty, so drift against h1.labels.PATTERNS would silently blank
    # every definition on the study's most confound-sensitive screen while
    # every other test still passed.
    body = client.get("/rate/alice").text
    assert str(escape(NONE_GUIDANCE)) in body
    for p in PATTERNS:
        assert str(escape(PATTERN_DEFINITIONS[p])) in body, f"definition missing for {p!r}"


def test_pattern_definitions_cannot_drift_from_the_label_vocabulary():
    assert set(PATTERN_DEFINITIONS) == set(PATTERNS)


def test_the_classifier_instructions_reach_the_rater(client):
    # These three sentences reach the classifier (Appendix A). The third is a
    # decision procedure, not framing: without it, on a multi-pattern
    # conversation the classifier applies "most frequently" while the rater
    # applies an unstated intuition, and the disagreement is an artifact of
    # the instrument rather than a finding (spec §5.3).
    body = client.get("/rate/alice").text
    for line in RATING_INSTRUCTIONS:
        assert str(escape(line)) in body, f"instruction missing: {line!r}"


def test_the_instruction_text_is_the_prompt_s_wording_warts_and_all(client):
    # The published prompt says "most appears most frequently" and "the user's
    # response". The spec preserves both deliberately. Repairing the grammar
    # here would silently paraphrase the instrument the classifier is given,
    # so this test exists to make such a "fix" fail loudly.
    joined = " ".join(RATING_INSTRUCTIONS)
    assert "most appears most frequently" in joined
    assert "the user's response" in joined


def test_submitting_a_sample_the_rater_was_never_assigned_is_rejected(client):
    client.get("/rate/alice")  # creates alice's assignments
    r = client.post(
        "/rate/alice/DOES-NOT-EXIST",
        data={"label": "Learning", "confidence": "high", "note": "", "started_at": "t0"},
        follow_redirects=False,
    )
    assert r.status_code == 404
    conn = connect(client.app.state.db_path)
    assert conn.execute("SELECT count(*) FROM judgments").fetchone()[0] == 0


def test_a_rater_cannot_submit_another_raters_sample(client):
    # bob has no assignments at all until he loads the screen.
    client.get("/rate/alice")
    r = client.post(
        "/rate/bob/s0",
        data={"label": "Learning", "confidence": "high", "note": "", "started_at": "t0"},
        follow_redirects=False,
    )
    assert r.status_code == 404


def test_a_whitespace_only_unratable_reason_is_rejected(client):
    # Otherwise it writes a judgment with label=NULL and reason "   ", which
    # counts toward progress but carries no information either way.
    client.get("/rate/alice")
    r = client.post(
        "/rate/alice/s0",
        data={"unratable_reason": "   ", "started_at": "t0"},
        follow_redirects=False,
    )
    assert r.status_code == 422
    conn = connect(client.app.state.db_path)
    assert conn.execute("SELECT count(*) FROM judgments").fetchone()[0] == 0


def test_an_unratable_reason_is_stored_stripped(client):
    client.get("/rate/alice")
    client.post(
        "/rate/alice/s0",
        data={"unratable_reason": "  corrupted transcript  ", "started_at": "t0"},
        follow_redirects=False,
    )
    conn = connect(client.app.state.db_path)
    row = conn.execute("SELECT * FROM judgments WHERE sample_id='s0'").fetchone()
    assert row["unratable_reason"] == "corrupted transcript"
