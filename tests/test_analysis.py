import pytest

from h1.analysis import agreement_report, cohens_kappa
from h1.db import connect, load_sample
from tests.test_db import _sample_file


def test_kappa_is_one_for_perfect_agreement():
    assert cohens_kappa(["A", "B", "A"], ["A", "B", "A"]) == pytest.approx(1.0)


def test_kappa_is_zero_for_chance_agreement():
    a = ["A", "A", "B", "B"]
    b = ["A", "B", "A", "B"]
    assert cohens_kappa(a, b) == pytest.approx(0.0)


def test_kappa_discriminates_per_rater_marginals():
    # Deliberately asymmetric marginals (a is 4A/1B, b is 2A/3B): every
    # other kappa test here has identical marginals for both raters, so a
    # pooled-distribution expected-agreement formula would coincidentally
    # match them too. This input tells the two formulas apart — do not
    # "simplify" it back to balanced marginals.
    a = ["A", "A", "A", "A", "B"]
    b = ["A", "A", "B", "B", "B"]
    assert cohens_kappa(a, b) == pytest.approx(0.2857142857142857)


def test_kappa_is_negative_for_systematic_disagreement():
    assert cohens_kappa(["A", "B"], ["B", "A"]) == pytest.approx(-1.0)


def test_kappa_rejects_mismatched_lengths():
    with pytest.raises(ValueError):
        cohens_kappa(["A"], ["A", "B"])


def test_kappa_is_one_when_both_raters_use_a_single_identical_category():
    # Without the `expected == 1.0` short-circuit this divides by zero
    # (observed == expected == 1.0, so (observed - expected) / (1 -
    # expected) is 0/0) — that is what this test guards against.
    assert cohens_kappa(["A", "A"], ["A", "A"]) == pytest.approx(1.0)


def test_kappa_rejects_empty_input():
    with pytest.raises(ValueError):
        cohens_kappa([], [])


def _conn(tmp_path, n=4):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=n), batch_size=n)
    return conn


def _judge(conn, rater, sid, label, conf="high"):
    conn.execute(
        "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
        " note, started_at, submitted_at, harness_version)"
        " VALUES (?, ?, 'blind', ?, ?, '', 't0', 't1', '0.1.0')",
        (rater, sid, label, conf),
    )
    conn.commit()


def test_report_separates_within_and_cross_bucket_disagreement(tmp_path):
    conn = _conn(tmp_path)
    # s0 agree; s1 within-bucket (both augmentation); s2 cross-bucket
    _judge(conn, "alice", "s0", "Learning")
    _judge(conn, "bob", "s0", "Learning")
    _judge(conn, "alice", "s1", "Learning")
    _judge(conn, "bob", "s1", "Validation")
    _judge(conn, "alice", "s2", "Learning")
    _judge(conn, "bob", "s2", "Directive")

    r = agreement_report(conn, "alice", "bob")
    assert r["n"] == 3
    assert r["raw_agreement"] == pytest.approx(1 / 3)
    assert r["within_bucket_disagreements"] == 1
    assert r["cross_bucket_disagreements"] == 1
    assert r["binary_agreement"] == pytest.approx(2 / 3)


def test_report_measures_none_rate_per_rater(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "None")
    _judge(conn, "bob", "s0", "Learning")
    _judge(conn, "alice", "s1", "None")
    _judge(conn, "bob", "s1", "None")
    r = agreement_report(conn, "alice", "bob")
    assert r["none_rate"] == {"alice": pytest.approx(1.0), "bob": pytest.approx(0.5)}


def test_report_only_uses_samples_both_raters_judged(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    _judge(conn, "bob", "s0", "Learning")
    _judge(conn, "alice", "s1", "Directive")  # bob never judged s1
    r = agreement_report(conn, "alice", "bob")
    assert r["n"] == 1


def test_report_breaks_agreement_down_by_confidence(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning", conf="high")
    _judge(conn, "bob", "s0", "Learning", conf="high")
    _judge(conn, "alice", "s1", "Learning", conf="low")
    _judge(conn, "bob", "s1", "Directive", conf="low")
    r = agreement_report(conn, "alice", "bob")
    assert r["agreement_by_confidence"]["high"] == pytest.approx(1.0)
    assert r["agreement_by_confidence"]["low"] == pytest.approx(0.0)
