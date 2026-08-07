import pytest

from h1.labels import LABELS, bucket
from h1.classifier.parse import PARSE_ERROR, parse_label, parse_thinking


def _completion(answer: str, thinking: str = "because") -> str:
    return f"<thinking>\n{thinking}\n</thinking>\n<answer>\n{answer}\n</answer>"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Directive", "Directive"),
        ("Feedback Loop", "Feedback Loop"),
        ("Task Iteration", "Task Iteration"),
        ("Learning", "Learning"),
        ("Validation", "Validation"),
        ("None", "None"),
    ],
)
def test_each_label_round_trips(raw, expected):
    assert parse_label(_completion(raw)) == expected


@pytest.mark.parametrize(
    "raw",
    ["feedback loop", "FEEDBACK LOOP", "  Feedback   Loop  ", "feedback\nloop"],
)
def test_casing_and_spacing_normalize_to_the_canonical_string(raw):
    """AEI's own strings are the output vocabulary; casing must not leak."""
    assert parse_label(_completion(raw)) == "Feedback Loop"


def test_quoted_none_is_accepted():
    """The prompt itself writes the label as 'None', so models echo the quotes."""
    assert parse_label(_completion("'None'")) == "None"


def test_missing_answer_tags_is_a_parse_error():
    assert parse_label("<thinking>hm</thinking> I think Directive.") == PARSE_ERROR


def test_prose_around_the_tags_is_tolerated():
    completion = "Sure! <answer>Learning</answer> Hope that helps."
    assert parse_label(completion) == "Learning"


def test_out_of_vocabulary_label_is_a_parse_error():
    assert parse_label(_completion("Collaboration")) == PARSE_ERROR


def test_empty_answer_is_a_parse_error():
    assert parse_label(_completion("")) == PARSE_ERROR


def test_repeated_identical_answers_are_accepted():
    completion = "<answer>Learning</answer><answer>Learning</answer>"
    assert parse_label(completion) == "Learning"


def test_conflicting_answers_are_a_parse_error():
    completion = "<answer>Learning</answer><answer>Validation</answer>"
    assert parse_label(completion) == PARSE_ERROR


def test_thinking_is_extracted():
    assert parse_thinking(_completion("Learning", "the user asks why")) == "the user asks why"


def test_thinking_is_none_when_absent():
    assert parse_thinking("<answer>Learning</answer>") is None


def test_malformed_thinking_is_none_and_does_not_break_the_label():
    completion = "<thinking>unclosed <answer>Learning</answer>"
    assert parse_thinking(completion) is None
    assert parse_label(completion) == "Learning"


def test_parse_error_is_not_a_label():
    """None is a substantive judgment; parse_error is an instrument failure.

    Merging them would inflate a published AEI metric with transport failures
    and corrupt the rater confusion matrix.
    """
    assert PARSE_ERROR not in LABELS
    with pytest.raises(ValueError):
        bucket(PARSE_ERROR)


def test_every_successful_parse_is_a_known_label():
    for label in LABELS:
        assert parse_label(_completion(label)) in LABELS
