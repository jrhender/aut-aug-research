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
    # No `None` here, so the five-pattern subset is the whole shared set.
    assert r["n_binary"] == 3
    assert r["binary_agreement"] == pytest.approx(2 / 3)
    assert r["none_none"] == 0
    assert r["none_vs_pattern"] == 0


def test_binary_measures_exclude_none_and_report_it_separately(tmp_path):
    # Spec §6.2: the automation/augmentation binary is defined over the five
    # patterns and `None` is "reported separately". Folding `None` in as a
    # third bucket inflates binary_agreement (a None-None pair would count as
    # agreement on the binary) and pollutes cross_bucket_disagreements with
    # None-calibration divergence rather than the automation-vs-augmentation
    # failure the number is supposed to measure.
    #
    # s0: both None            -> none_none, in NEITHER binary numerator nor n
    # s1: None vs a pattern    -> none_vs_pattern, excluded from the binary
    # s2: cross-bucket         -> the only genuine binary disagreement
    # s3: same bucket, differing label -> within-bucket, binary agreement
    conn = _conn(tmp_path, n=4)
    _judge(conn, "alice", "s0", "None")
    _judge(conn, "bob", "s0", "None")
    _judge(conn, "alice", "s1", "None")
    _judge(conn, "bob", "s1", "Directive")
    _judge(conn, "alice", "s2", "Learning")
    _judge(conn, "bob", "s2", "Directive")
    _judge(conn, "alice", "s3", "Learning")
    _judge(conn, "bob", "s3", "Validation")

    r = agreement_report(conn, "alice", "bob")
    # 6-way measures still span every shared item, `None` included.
    assert r["n"] == 4
    assert r["raw_agreement"] == pytest.approx(1 / 4)

    assert r["n_binary"] == 2  # s2 and s3 only
    assert r["binary_agreement"] == pytest.approx(1 / 2)
    assert r["cross_bucket_disagreements"] == 1  # s2, not s1
    assert r["within_bucket_disagreements"] == 1  # s3
    assert r["none_none"] == 1
    assert r["none_vs_pattern"] == 1


def test_none_none_is_not_binary_agreement(tmp_path):
    # The pre-fix behaviour: bucket("None") == "none", so this scored
    # binary_agreement == 1.0 on a set containing no pattern at all.
    conn = _conn(tmp_path, n=2)
    _judge(conn, "alice", "s0", "None")
    _judge(conn, "bob", "s0", "None")
    _judge(conn, "alice", "s1", "Learning")
    _judge(conn, "bob", "s1", "Directive")

    r = agreement_report(conn, "alice", "bob")
    assert r["raw_agreement"] == pytest.approx(1 / 2)  # 6-way: s0 agrees
    assert r["n_binary"] == 1
    assert r["binary_agreement"] == pytest.approx(0.0)
    assert r["none_none"] == 1


def test_binary_agreement_is_none_when_no_item_has_a_pattern_from_both(tmp_path):
    # 0.0 would read as total disagreement; there is simply nothing to measure.
    conn = _conn(tmp_path, n=2)
    _judge(conn, "alice", "s0", "None")
    _judge(conn, "bob", "s0", "Learning")
    _judge(conn, "alice", "s1", "None")
    _judge(conn, "bob", "s1", "None")

    r = agreement_report(conn, "alice", "bob")
    assert r["n"] == 2
    assert r["n_binary"] == 0
    assert r["binary_agreement"] is None
    assert r["none_none"] == 1
    assert r["none_vs_pattern"] == 1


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
