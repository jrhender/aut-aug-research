import pytest

from h1.classifier.parse import PARSE_ERROR
from h1.classifier.report import DEFAULT_THRESHOLD, format_report, parse_error_report


def _records(specs):
    return [
        {"label": label, "n_turns": n_turns, "gwa_id": gwa}
        for label, n_turns, gwa in specs
    ]


def test_counts_and_rate():
    records = _records(
        [("Learning", 1, "A"), ("Directive", 2, "A"), (PARSE_ERROR, 3, "B")]
    )
    report = parse_error_report(records)
    assert report["n"] == 3
    assert report["n_parse_error"] == 1
    assert report["rate"] == pytest.approx(1 / 3)


def test_a_clean_run_is_under_threshold():
    report = parse_error_report(_records([("Learning", 1, "A")] * 20))
    assert report["rate"] == 0.0
    assert report["over_threshold"] is False


def test_the_threshold_is_five_percent_by_default():
    assert DEFAULT_THRESHOLD == 0.05


def test_exceeding_the_threshold_is_flagged():
    records = _records([("Learning", 1, "A")] * 9 + [(PARSE_ERROR, 1, "A")])
    assert parse_error_report(records)["over_threshold"] is True


def test_threshold_is_configurable():
    records = _records([("Learning", 1, "A")] * 9 + [(PARSE_ERROR, 1, "A")])
    assert parse_error_report(records, threshold=0.5)["over_threshold"] is False


def test_none_is_never_counted_as_a_failure():
    """None is a judgment the prompt solicits, not an instrument failure."""
    report = parse_error_report(_records([("None", 1, "A")] * 10))
    assert report["n_parse_error"] == 0
    assert report["rate"] == 0.0


def test_breakdown_by_turn_bucket_finds_a_concentrated_failure():
    """A failure concentrated in the long tail deletes the augmentation modes."""
    records = _records(
        [("Learning", 1, "A")] * 10 + [(PARSE_ERROR, 40, "A")] * 3
    )
    buckets = parse_error_report(records)["by_turn_bucket"]
    assert buckets["1"]["n_parse_error"] == 0
    assert buckets["11+"]["n_parse_error"] == 3
    assert buckets["11+"]["rate"] == pytest.approx(1.0)


def test_breakdown_by_gwa():
    records = _records(
        [("Learning", 1, "A")] * 3 + [(PARSE_ERROR, 1, "B")] + [("Learning", 1, "B")]
    )
    by_gwa = parse_error_report(records)["by_gwa"]
    assert by_gwa["A"]["n_parse_error"] == 0
    assert by_gwa["B"]["n_parse_error"] == 1
    assert by_gwa["B"]["n"] == 2


def test_empty_input_does_not_divide_by_zero():
    report = parse_error_report([])
    assert report["n"] == 0
    assert report["rate"] == 0.0
    assert report["over_threshold"] is False


def test_zero_turns_fails_loudly():
    with pytest.raises(ValueError, match="n_turns"):
        parse_error_report(_records([("Learning", 0, "A")]))


def test_format_report_mentions_the_rate_and_the_worst_bucket():
    records = _records([("Learning", 1, "A")] * 10 + [(PARSE_ERROR, 40, "A")] * 3)
    text = format_report(parse_error_report(records))
    assert "parse_error" in text
    assert "11+" in text


def test_format_survives_a_draw_with_no_gwa_stratification():
    """H2's draw is stratified by task and carries no gwa_id at all.

    `sample_metadata` fills absent fields with None rather than raising, so
    such a run reaches the report with one None-keyed GWA group. This report
    prints BEFORE write_labels in cli.py, so a TypeError here throws away a
    completed run's labels -- at H2's 22,441 samples that is an hour and ~$9
    lost to a formatting call, and there is no resume.
    """
    records = _records([("Learning", 2, None), (PARSE_ERROR, 5, None)])
    text = format_report(parse_error_report(records, threshold=1.0))
    assert "(no GWA)" in text
    # Not "None": that is a substantive AEI label, and the one value here that
    # must never read as an absence.
    assert "None" not in text
