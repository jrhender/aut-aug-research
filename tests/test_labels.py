import pytest

from h1.labels import CONFIDENCES, LABELS, NONE, PATTERNS, bucket


def test_labels_are_the_exact_classifier_output_strings():
    assert LABELS == (
        "Directive",
        "Feedback Loop",
        "Task Iteration",
        "Learning",
        "Validation",
        "None",
    )


def test_none_is_not_a_collaboration_pattern():
    assert NONE == "None"
    assert NONE not in PATTERNS
    assert len(PATTERNS) == 5
    assert set(PATTERNS) | {NONE} == set(LABELS)


def test_bucket_maps_patterns_to_automation_and_augmentation():
    assert bucket("Directive") == "automation"
    assert bucket("Feedback Loop") == "automation"
    assert bucket("Task Iteration") == "augmentation"
    assert bucket("Learning") == "augmentation"
    assert bucket("Validation") == "augmentation"


def test_bucket_reports_none_separately():
    assert bucket("None") == "none"


def test_bucket_rejects_unknown_labels():
    with pytest.raises(ValueError):
        bucket("Directive ")


def test_confidences():
    assert CONFIDENCES == ("low", "medium", "high")
