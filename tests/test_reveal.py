"""Phase 2 — the reveal screen, its gate, and the adequacy statistic.

The gate and the single-label property are the two things worth most of the
attention here. The gate decides the phase-2 denominator; the single-label
property is the phase-2 form of §5.5's blinding claim, now that a database can
hold several judges' labels for the same conversation.
"""

import pytest
from fastapi.testclient import TestClient

from h1.analysis import adequacy_report, agreement_report, comparison_report, rater
from h1.app import ADEQUACY_QUESTION, create_app
from h1.db import connect, ensure_assignments, load_sample, revealed_label

from tests.test_app import _sample_file

REVEALED = {"s0": "Feedback Loop", "s1": "Directive", "s2": "Learning"}
# A second stored judge that disagrees on every sample. None of these may
# reach a phase-2 page: the harness reveals one run, not whatever it holds.
OTHER = {"s0": "Task Iteration", "s1": "Validation", "s2": "None"}


def _store(tmp_path, *, revealed=None, other=None, reveal_run="run1", n=3):
    db = tmp_path / "r.sqlite"
    conn = connect(db)
    load_sample(conn, _sample_file(tmp_path, n=n), batch_size=n)
    for run_id, labels in (("run1", revealed), ("run2", other)):
        if labels is None:
            continue
        conn.execute(
            "INSERT INTO classifier_runs (run_id, model_id, prompt_version,"
            " renderer_version, draw_sha256, imported_at)"
            " VALUES (?, ?, 'aei-f3', 'r1', 'deadbeef', 't')",
            (run_id, f"model-{run_id}"),
        )
        for sample_id, label in labels.items():
            conn.execute(
                "INSERT INTO classifier_labels (sample_id, run_id, label)"
                " VALUES (?, ?, ?)",
                (sample_id, run_id, label),
            )
    if reveal_run:
        conn.execute(
            "INSERT INTO run_config (key, value) VALUES ('reveal_run_id', ?)",
            (reveal_run,),
        )
    conn.commit()
    return db, conn


def _client(tmp_path, **kwargs):
    db, conn = _store(tmp_path, **kwargs)
    conn.close()
    return TestClient(create_app(db))


def _shown(response) -> tuple[str, str]:
    """The sample and the single classifier label the page names."""
    body = response.text
    assert body.count("data-classifier-label=") == 1, "exactly one label per page"
    label = body.split('data-classifier-label="')[1].split('"')[0]
    sample_id = body.split('name="sample_id" value="')[1].split('"')[0]
    return sample_id, label


# --- the gate ---------------------------------------------------------------


def test_the_reveal_phase_refuses_to_open_before_a_run_is_registered(tmp_path):
    client = _client(tmp_path, revealed=REVEALED, reveal_run=None)
    response = client.get("/reveal/alice")
    assert response.status_code == 409
    assert "reveal_run_id" in response.json()["detail"]


def test_samples_the_revealed_run_did_not_label_are_never_assigned(tmp_path):
    """A parse failure leaves the sample out of phase 2 entirely (spec §8)."""
    db, conn = _store(tmp_path, revealed={"s0": "Directive", "s2": "Learning"})
    ensure_assignments(conn, "alice", "reveal")
    assigned = {
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE phase = 'reveal'"
        )
    }
    assert assigned == {"s0", "s2"}


def test_another_judges_label_does_not_admit_a_sample(tmp_path):
    """The gate is evaluated against the revealed run alone."""
    db, conn = _store(
        tmp_path,
        revealed={"s0": "Directive"},
        other={"s0": "Directive", "s1": "Learning", "s2": "None"},
    )
    ensure_assignments(conn, "alice", "reveal")
    assigned = {
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE phase = 'reveal'"
        )
    }
    assert assigned == {"s0"}


def test_the_phase_2_denominator_is_the_assignment_count(tmp_path):
    client = _client(tmp_path, revealed={"s0": "Directive", "s1": "Learning"})
    assert "0 / 2" in client.get("/reveal/alice").text


def test_revealed_label_cannot_return_another_runs_label(tmp_path):
    db, conn = _store(tmp_path, revealed=REVEALED, other=OTHER)
    for sample_id, label in REVEALED.items():
        assert revealed_label(conn, sample_id) == label


# --- one label reaches the page ---------------------------------------------


def test_the_page_names_exactly_the_revealed_runs_label(tmp_path):
    client = _client(tmp_path, revealed=REVEALED, other=OTHER)
    for _ in range(3):
        response = client.get("/reveal/alice")
        sample_id, label = _shown(response)
        assert label == REVEALED[sample_id]
        assert label != OTHER[sample_id]
        client.post(
            f"/reveal/alice/{sample_id}",
            data={"started_at": "t", "adequacy": "yes"},
        )


def test_the_reference_panel_is_not_an_answer(tmp_path):
    """It lists every pattern, so it must carry no input the rater can submit."""
    client = _client(tmp_path, revealed=REVEALED, other=OTHER)
    body = client.get("/reveal/alice").text
    reference = body.split('<details class="reference">')[1]
    assert "<input" not in reference
    # And no radio anywhere offers a pattern as an answer: phase 2 asks
    # yes/no, so a stray label radio would be a different instrument.
    assert 'name="label"' not in body
    assert 'name="confidence"' not in body


def test_the_question_is_appendix_c_s(tmp_path):
    """Pinned: "best categorization" is what makes the number comparable."""
    assert ADEQUACY_QUESTION == (
        "Does this label represent the best categorization for this conversation?"
    )
    client = _client(tmp_path, revealed=REVEALED)
    assert ADEQUACY_QUESTION in client.get("/reveal/alice").text


def test_a_none_label_is_revealed_and_asked_about(tmp_path):
    """Classifier spec §8.7: `None` items are not filtered out of phase 2."""
    client = _client(tmp_path, revealed={"s0": "None"})
    sample_id, label = _shown(client.get("/reveal/alice"))
    assert (sample_id, label) == ("s0", "None")


# --- order ------------------------------------------------------------------


def test_the_reveal_order_differs_from_the_blind_order(tmp_path):
    """Spec §5.2's mitigation for the re-read cost of a second sitting."""
    db, conn = _store(tmp_path, revealed=REVEALED, n=3)
    ensure_assignments(conn, "alice", "blind")
    ensure_assignments(conn, "alice", "reveal")
    orders = {}
    for phase in ("blind", "reveal"):
        orders[phase] = [
            r[0]
            for r in conn.execute(
                "SELECT sample_id FROM assignments WHERE rater_id = 'alice'"
                " AND phase = ? ORDER BY display_order",
                (phase,),
            )
        ]
    assert sorted(orders["blind"]) == sorted(orders["reveal"])
    assert orders["blind"] != orders["reveal"]


# --- submitting -------------------------------------------------------------


def test_submitting_records_adequacy_and_nothing_else(tmp_path):
    db, conn = _store(tmp_path, revealed=REVEALED)
    conn.close()
    client = TestClient(create_app(db))
    sample_id, _ = _shown(client.get("/reveal/alice"))
    client.post(
        f"/reveal/{'alice'}/{sample_id}",
        data={"started_at": "t", "adequacy": "no", "note": "too coarse"},
    )

    conn = connect(db)
    row = conn.execute("SELECT * FROM judgments").fetchone()
    assert row["phase"] == "reveal"
    assert row["adequacy"] == 0
    assert row["label"] is None and row["confidence"] is None
    assert row["note"] == "too coarse"


def test_yes_and_no_store_as_one_and_zero(tmp_path):
    db, conn = _store(tmp_path, revealed=REVEALED)
    conn.close()
    client = TestClient(create_app(db))
    for answer in ("yes", "no"):
        sample_id, _ = _shown(client.get("/reveal/alice"))
        client.post(
            f"/reveal/alice/{sample_id}", data={"started_at": "t", "adequacy": answer}
        )
    conn = connect(db)
    assert [r[0] for r in conn.execute(
        "SELECT adequacy FROM judgments ORDER BY judgment_id"
    )] == [1, 0]


@pytest.mark.parametrize("answer", ["maybe", "", "1"])
def test_refuses_an_answer_outside_the_scale(tmp_path, answer):
    client = _client(tmp_path, revealed=REVEALED)
    sample_id, _ = _shown(client.get("/reveal/alice"))
    response = client.post(
        f"/reveal/alice/{sample_id}", data={"started_at": "t", "adequacy": answer}
    )
    assert response.status_code == 422


def test_refuses_a_sample_this_rater_was_not_assigned(tmp_path):
    """Including one the revealed run never labelled."""
    client = _client(tmp_path, revealed={"s0": "Directive"})
    client.get("/reveal/alice")  # create the assignments
    response = client.post(
        "/reveal/alice/s1", data={"started_at": "t", "adequacy": "yes"}
    )
    assert response.status_code == 404


def test_progress_advances_and_the_phase_completes(tmp_path):
    client = _client(tmp_path, revealed=REVEALED)
    for expected in range(3):
        response = client.get("/reveal/alice")
        assert f"{expected} / 3" in response.text
        sample_id, _ = _shown(response)
        client.post(
            f"/reveal/alice/{sample_id}", data={"started_at": "t", "adequacy": "yes"}
        )
    assert "Phase complete" in client.get("/reveal/alice").text


def test_a_resubmission_is_a_revision(tmp_path):
    db, conn = _store(tmp_path, revealed=REVEALED)
    conn.close()
    client = TestClient(create_app(db))
    sample_id, _ = _shown(client.get("/reveal/alice"))
    for answer in ("yes", "no"):
        client.post(
            f"/reveal/alice/{sample_id}", data={"started_at": "t", "adequacy": answer}
        )
    conn = connect(db)
    assert conn.execute(
        "SELECT count(*) FROM judgments WHERE sample_id = ?", (sample_id,)
    ).fetchone()[0] == 2
    assert adequacy_report(conn, "alice")["n_judged"] == 1


# --- the adequacy statistic -------------------------------------------------


def _judge_all(conn, answers, rater_id="alice"):
    ensure_assignments(conn, rater_id, "reveal")
    for sample_id, answer in answers.items():
        conn.execute(
            "INSERT INTO judgments (rater_id, sample_id, phase, adequacy, note,"
            " started_at, submitted_at, harness_version)"
            " VALUES (?, ?, 'reveal', ?, '', 't', 't', '0.1.0')",
            (rater_id, sample_id, int(answer)),
        )
    conn.commit()


def _blind(conn, labels, rater_id="alice"):
    for sample_id, label in labels.items():
        conn.execute(
            "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
            " note, started_at, submitted_at, harness_version)"
            " VALUES (?, ?, 'blind', ?, 'high', '', 't', 't', '0.1.0')",
            (rater_id, sample_id, label),
        )
    conn.commit()


def test_adequacy_rate_and_both_denominators(tmp_path):
    """`None` is asked about but excluded from the AEI-faithful figure."""
    db, conn = _store(tmp_path, revealed={"s0": "Directive", "s1": "Learning", "s2": "None"})
    _judge_all(conn, {"s0": True, "s1": False, "s2": True})

    report = adequacy_report(conn, "alice")
    assert report["n_judged"] == 3
    assert report["adequacy_rate"] == 2 / 3
    # s2 leaves: Appendix C's validation names only the five patterns.
    assert report["n_five_pattern"] == 2
    assert report["adequacy_rate_five_pattern"] == 1 / 2
    assert report["draw_size"] == 3 and report["n_assigned"] == 3


def test_the_permissiveness_gap_is_the_headline(tmp_path):
    """Spec §5.2: the gap between adequacy and blind agreement is a result.

    The rater disagreed with two of three labels blind, but on judging them
    afterwards accepted one as defensible: blind 1/3, adequacy 2/3.
    """
    db, conn = _store(tmp_path, revealed={"s0": "Directive", "s1": "Learning", "s2": "Validation"})
    _blind(conn, {"s0": "Directive", "s1": "Task Iteration", "s2": "Learning"})
    _judge_all(conn, {"s0": True, "s1": True, "s2": False})

    report = adequacy_report(conn, "alice")
    assert report["n_blind_and_reveal"] == 3
    assert report["blind_agreement"] == 1 / 3
    assert report["adequacy_over_same_items"] == 2 / 3
    assert report["permissiveness_gap"] == pytest.approx(1 / 3)
    # Where the gap comes from: a label the rater would not have chosen, but
    # accepts as the best categorization once shown it.
    assert report["n_concordant"] == 1
    assert report["adequacy_when_blind_agreed"] == 1.0
    assert report["n_discordant"] == 2
    assert report["adequacy_when_blind_differed"] == 1 / 2


def test_adequacy_broken_down_by_label_and_turns(tmp_path):
    db, conn = _store(tmp_path, revealed={"s0": "Directive", "s1": "Directive", "s2": "Learning"})
    _judge_all(conn, {"s0": True, "s1": False, "s2": True})

    report = adequacy_report(conn, "alice")
    assert report["by_classifier_label"]["Directive"] == {"n": 2, "adequacy_rate": 0.5}
    assert report["by_classifier_label"]["Learning"] == {"n": 1, "adequacy_rate": 1.0}
    # The fixture conversations are two turns each.
    assert report["by_turns"]["2-3"] == {"n": 3, "adequacy_rate": 2 / 3}


def test_adequacy_report_refuses_when_the_phase_has_not_run(tmp_path):
    db, conn = _store(tmp_path, revealed=REVEALED)
    with pytest.raises(ValueError, match="no phase-2 judgments"):
        adequacy_report(conn, "alice")


def test_a_partial_sitting_reports_judged_against_assigned(tmp_path):
    db, conn = _store(tmp_path, revealed=REVEALED)
    _judge_all(conn, {"s0": True})
    report = adequacy_report(conn, "alice")
    assert (report["n_judged"], report["n_assigned"]) == (1, 3)


# --- the analysis defect classifier spec §8.5 recorded ----------------------


def test_agreement_report_refuses_the_reveal_phase_by_name(tmp_path):
    """It used to return "no shared labelled samples", which is true and
    unhelpful: phase 2 records no labels at all."""
    db, conn = _store(tmp_path, revealed=REVEALED)
    _judge_all(conn, {"s0": True})
    with pytest.raises(ValueError, match="use adequacy_report"):
        agreement_report(conn, "alice", "bob", phase="reveal")


def test_comparison_report_says_so_too(tmp_path):
    db, conn = _store(tmp_path, revealed=REVEALED)
    _judge_all(conn, {"s0": True})
    with pytest.raises(ValueError, match="use adequacy_report"):
        comparison_report(conn, rater("alice", "reveal"), rater("bob"))
