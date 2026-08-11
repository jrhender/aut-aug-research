"""Judge-vs-rater and judge-vs-judge comparison (spec §6.3).

The tests that matter here are about denominators. §6.3 reports two, and a
reader who mixes them up gets a number that is wrong by double digits in the
flattering direction, so each is pinned against a fixture whose arithmetic can
be checked by hand.
"""

import json

import pytest

from h1.analysis import (
    comparison_report,
    concurring_samples,
    judge,
    rater,
)
from h1.db import connect, load_sample

from tests.test_import_labels import _sample_file


def _store(tmp_path, n=8):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n), batch_size=n)
    return conn


def _judgments(conn, rater_id, labels, confidences=None, phase="blind"):
    for i, (sample_id, label) in enumerate(labels.items()):
        conn.execute(
            "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
            " note, started_at, submitted_at, harness_version)"
            " VALUES (?, ?, ?, ?, ?, '', 't', 't', '0.1.0')",
            (
                rater_id,
                sample_id,
                phase,
                label,
                (confidences or {}).get(sample_id, "high"),
            ),
        )
    conn.commit()


def _run(conn, run_id, labels, *, model_id="m1", prompt_version="p1",
         renderer_version="1.0.0", draw_sha256=None):
    if draw_sha256 is None:
        draw_sha256 = conn.execute(
            "SELECT value FROM run_config WHERE key = 'sample_sha256'"
        ).fetchone()[0]
    conn.execute(
        "INSERT INTO classifier_runs (run_id, model_id, prompt_version,"
        " renderer_version, draw_sha256, imported_at) VALUES (?, ?, ?, ?, ?, 't')",
        (run_id, model_id, prompt_version, renderer_version, draw_sha256),
    )
    conn.executemany(
        "INSERT INTO classifier_labels (sample_id, run_id, label) VALUES (?, ?, ?)",
        [(sid, run_id, label) for sid, label in labels.items()],
    )
    conn.commit()


# --- the two denominators ---------------------------------------------------


def test_the_two_denominators_are_different_numbers(tmp_path):
    """Hand-checkable: 4 shared items, 1 involves None.

    Full sample: s0 and s1 agree, s2 and s3 do not -> 2/4.
    AEI-faithful: s3 leaves (the judge said None), so 2/3 of the rest.
    """
    conn = _store(tmp_path)
    _judgments(conn, "alice", {
        "s0": "Directive", "s1": "Learning", "s2": "Learning", "s3": "Validation",
    })
    _run(conn, "run1", {
        "s0": "Directive", "s1": "Learning", "s2": "Directive", "s3": "None",
    })

    report = comparison_report(conn, judge("run1"), rater("alice"))
    assert report["n_full"] == 4
    assert report["agreement_full"] == 2 / 4
    assert report["n_five_pattern"] == 3
    assert report["agreement_five_pattern"] == 2 / 3
    # The AEI-faithful figure is the higher one here, which is exactly why
    # §6.3 refuses to let either be reported alone.
    assert report["agreement_five_pattern"] > report["agreement_full"]


def test_binary_shares_the_five_pattern_denominator(tmp_path):
    """`Learning` vs `Validation` is a within-bucket miss: exact disagreement,
    binary agreement."""
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Learning", "s1": "Directive"})
    _run(conn, "run1", {"s0": "Validation", "s1": "Task Iteration"})

    report = comparison_report(conn, judge("run1"), rater("alice"))
    assert report["n_five_pattern"] == 2
    assert report["agreement_five_pattern"] == 0.0
    assert report["binary_agreement"] == 1 / 2
    assert report["within_bucket_disagreements"] == 1
    assert report["cross_bucket_disagreements"] == 1


def test_five_pattern_measures_are_none_when_there_is_no_subset(tmp_path):
    """0.0 would read as total disagreement rather than "not measurable"."""
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "None", "s1": "None"})
    _run(conn, "run1", {"s0": "Directive", "s1": "None"})

    report = comparison_report(conn, judge("run1"), rater("alice"))
    assert report["n_five_pattern"] == 0
    assert report["agreement_five_pattern"] is None
    assert report["binary_agreement"] is None


# --- None is reported, never filtered ---------------------------------------


def test_none_calibration_is_broken_out(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "None", "s1": "None", "s2": "Directive"})
    _run(conn, "run1", {"s0": "None", "s1": "Directive", "s2": "Directive"})

    report = comparison_report(conn, judge("run1"), rater("alice"))
    assert report["none_rate"] == {"run1": 1 / 3, "alice (blind)": 2 / 3}
    # Over items *either* source called None, not over everything: 2 such
    # items, agreeing on one.
    assert report["n_either_none"] == 2
    assert report["none_concordance"] == 1 / 2
    # And the None items are still in the full-sample denominator.
    assert report["n_full"] == 3


# --- one function, three comparisons ----------------------------------------


def test_judge_vs_judge_uses_the_same_function(tmp_path):
    conn = _store(tmp_path)
    _run(conn, "run1", {"s0": "Directive", "s1": "Learning"})
    _run(conn, "run2", {"s0": "Directive", "s1": "Directive"}, model_id="m2")

    report = comparison_report(conn, judge("run1"), judge("run2"))
    assert report["n_full"] == 2 and report["agreement_full"] == 0.5
    assert report["source_a"]["model_id"] == "m1"
    assert report["source_b"]["model_id"] == "m2"


def test_rater_vs_rater_uses_the_same_function(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive", "s1": "Learning"})
    _judgments(conn, "bob", {"s0": "Directive", "s1": "Validation"})

    report = comparison_report(conn, rater("alice"), rater("bob"))
    assert report["n_full"] == 2 and report["agreement_full"] == 0.5


def test_a_rater_source_is_scoped_to_its_phase(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive"}, phase="blind")
    _judgments(conn, "alice", {"s1": "Learning"}, phase="reveal")
    _run(conn, "run1", {"s0": "Learning", "s1": "Learning"})

    blind = comparison_report(conn, judge("run1"), rater("alice"))
    assert blind["n_full"] == 1 and blind["agreement_full"] == 0.0
    revealed = comparison_report(conn, judge("run1"), rater("alice", "reveal"))
    assert revealed["n_full"] == 1 and revealed["agreement_full"] == 1.0


# --- spec §6.3's concurrence sensitivity ------------------------------------


def test_restricting_to_the_samples_two_raters_concur_on(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive", "s1": "Learning", "s2": "Learning"})
    _judgments(conn, "bob", {"s0": "Directive", "s1": "Learning", "s2": "Validation"})
    _run(conn, "run1", {"s0": "Directive", "s1": "Directive", "s2": "Learning"})

    concurring = concurring_samples(conn, "alice", "bob")
    assert concurring == {"s0", "s1"}

    report = comparison_report(
        conn, judge("run1"), rater("alice"), only_samples=concurring
    )
    assert report["n_full"] == 2
    assert report["agreement_full"] == 0.5
    assert report["n_excluded_by_restriction"] == 1


def test_the_concurrence_set_is_unavailable_with_one_rater(tmp_path):
    """Single-rater: refuse rather than silently restrict to nothing."""
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive"})
    with pytest.raises(ValueError, match="no labelled judgments"):
        concurring_samples(conn, "alice", "bob")


# --- provenance and comparability (classifier spec §8.6) --------------------


def test_two_runs_on_different_instruments_are_flagged_not_refused(tmp_path):
    conn = _store(tmp_path)
    _run(conn, "run1", {"s0": "Directive"})
    _run(conn, "run2", {"s0": "Directive"}, prompt_version="p2", model_id="m2")

    report = comparison_report(conn, judge("run1"), judge("run2"))
    assert any("prompt_version" in w for w in report["comparability_warnings"])
    assert report["agreement_full"] == 1.0  # flagged, still computed


def test_a_run_against_another_draw_is_flagged(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive"})
    _run(conn, "run1", {"s0": "Directive"}, draw_sha256="f" * 64)

    report = comparison_report(conn, judge("run1"), rater("alice"))
    assert any("different draw" in w for w in report["comparability_warnings"])


def test_matching_instruments_raise_no_warnings(tmp_path):
    conn = _store(tmp_path)
    _run(conn, "run1", {"s0": "Directive"})
    _run(conn, "run2", {"s0": "Learning"}, model_id="m2")
    assert comparison_report(conn, judge("run1"), judge("run2"))[
        "comparability_warnings"
    ] == []


# --- where the disagreement is ----------------------------------------------


def test_confusion_and_turn_breakdown(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Learning", "s1": "Learning", "s2": "Directive"})
    _run(conn, "run1", {"s0": "Directive", "s1": "Directive", "s2": "Directive"})

    report = comparison_report(conn, judge("run1"), rater("alice"))
    # Keyed source_a -> source_b, which is the judge's label first.
    assert report["confusion"] == {"Directive -> Learning": 2}
    # The fixture is all single-turn, so one bucket holding everything.
    assert report["agreement_by_turns"] == {"1": 1 / 3}


def test_agreement_by_confidence_follows_the_source_that_has_one(tmp_path):
    """A judge has no confidence, so argument order must not decide the axis.

    Passing the judge first previously produced an empty breakdown, which
    reads as "no confidence was recorded" rather than "you passed the
    arguments the other way round".
    """
    conn = _store(tmp_path)
    _judgments(
        conn,
        "alice",
        {"s0": "Directive", "s1": "Learning"},
        confidences={"s0": "high", "s1": "low"},
    )
    _run(conn, "run1", {"s0": "Directive", "s1": "Directive"})

    for report in (
        comparison_report(conn, judge("run1"), rater("alice")),
        comparison_report(conn, rater("alice"), judge("run1")),
    ):
        assert report["confidence_axis"] == "alice (blind)"
        assert report["agreement_by_confidence"] == {"high": 1.0, "low": 0.0}


def test_no_confidence_axis_when_neither_source_has_one(tmp_path):
    conn = _store(tmp_path)
    _run(conn, "run1", {"s0": "Directive"})
    _run(conn, "run2", {"s0": "Learning"}, model_id="m2")

    report = comparison_report(conn, judge("run1"), judge("run2"))
    assert report["confidence_axis"] is None
    assert report["agreement_by_confidence"] == {}


def test_the_rater_axis_is_the_first_rater_when_both_are_raters(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive"}, confidences={"s0": "low"})
    _judgments(conn, "bob", {"s0": "Learning"}, confidences={"s0": "high"})

    report = comparison_report(conn, rater("alice"), rater("bob"))
    assert report["confidence_axis"] == "alice (blind)"
    assert report["agreement_by_confidence"] == {"low": 0.0}


# --- refusals ---------------------------------------------------------------


def test_refuses_a_run_with_no_labels(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive"})
    with pytest.raises(ValueError, match="no labels for run"):
        comparison_report(conn, judge("never-imported"), rater("alice"))


def test_refuses_sources_with_no_shared_samples(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive"})
    _run(conn, "run1", {"s1": "Directive"})
    with pytest.raises(ValueError, match="share no labelled samples"):
        comparison_report(conn, judge("run1"), rater("alice"))


def test_unratable_judgments_do_not_enter_the_comparison(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive"})
    conn.execute(
        "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
        " unratable_reason, started_at, submitted_at, harness_version)"
        " VALUES ('alice', 's1', 'blind', NULL, NULL, 'garbled', 't', 't', '0.1.0')"
    )
    conn.commit()
    _run(conn, "run1", {"s0": "Directive", "s1": "Learning"})

    assert comparison_report(conn, judge("run1"), rater("alice"))["n_full"] == 1


def test_a_revised_judgment_is_the_one_compared(tmp_path):
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive"})
    _judgments(conn, "alice", {"s0": "Learning"})  # revision, appended
    _run(conn, "run1", {"s0": "Learning"})

    assert comparison_report(conn, judge("run1"), rater("alice"))["agreement_full"] == 1.0


def test_the_report_is_json_serializable(tmp_path):
    """It gets archived to a file; a dict that will not serialize is useless."""
    conn = _store(tmp_path)
    _judgments(conn, "alice", {"s0": "Directive", "s1": "None"})
    _run(conn, "run1", {"s0": "Learning", "s1": "None"})
    json.dumps(comparison_report(conn, judge("run1"), rater("alice")))
