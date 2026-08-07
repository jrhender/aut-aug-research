import json

import pytest

from h1.classifier.parse import PARSE_ERROR
from h1.classifier.task import build_samples, collaboration_pattern

_RECORD = {
    "record_type": "sample",
    "sample_id": "aaa",
    "conversation_hash": "h1",
    "shard": "train-00000-of-00041.parquet",
    "n_turns": 2,
    "primary_task_id": "3924",
    "primary_task_statement": "Prepare reports",
    "gwa_id": "4.A.1.a.1",
    "gwa_name": "Getting Information",
    "n_matched_tasks": 3,
    "model": "gpt-4o-mini",
    "timestamp": "2024-11-25 06:12:57",
    "toxic": False,
    "redacted": False,
    "draw_order": 0,
    "conversation": [
        {"role": "user", "content": "why does this work?"},
        {"role": "assistant", "content": "because"},
    ],
}


def _write_draw(tmp_path, records):
    path = tmp_path / "sample.jsonl"
    header = {"record_type": "header", "seed": 1, "n_selected": len(records)}
    lines = [json.dumps(header)] + [json.dumps(r) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_sample_id_comes_from_the_draw():
    samples = build_samples([_RECORD])
    assert samples[0].id == "aaa"


def test_sample_input_is_the_filled_prompt():
    sample = build_samples([_RECORD])[0]
    assert "why does this work?" in sample.input
    assert "Human: why does this work?" in sample.input
    assert "{conversation}" not in sample.input


def test_sample_metadata_carries_the_covariates():
    metadata = build_samples([_RECORD])[0].metadata
    assert metadata["gwa_id"] == "4.A.1.a.1"
    assert metadata["n_turns"] == 2
    assert "conversation" not in metadata


def _always(content: str):
    """mockllm custom_outputs: a callable, so every sample gets this output.

    An iterable would be consumed by the first sample and later ones would
    silently fall back to mockllm's default string.
    """
    from inspect_ai.model import ModelOutput

    def respond(*_args, **_kwargs):
        return ModelOutput.from_content(model="mockllm/model", content=content)

    return respond


def _run(tmp_path, records, content):
    from inspect_ai import eval

    return eval(
        collaboration_pattern(
            sample_path=_write_draw(tmp_path, records), expected_sha256=None
        ),
        model="mockllm/model",
        model_args={"custom_outputs": _always(content)},
        display="none",
        log_dir=str(tmp_path / "logs"),
    )[0]


def test_eval_records_a_parsed_label(tmp_path):
    """End to end through Inspect with a stubbed model. No network."""
    log = _run(
        tmp_path,
        [_RECORD],
        "<thinking>the user asks why</thinking><answer>Learning</answer>",
    )
    score = next(iter(log.samples[0].scores.values()))
    assert score.value == "Learning"
    assert score.answer == "Learning"
    assert score.metadata["thinking"] == "the user asks why"


def test_eval_records_a_parse_error_without_calling_it_none(tmp_path):
    log = _run(tmp_path, [_RECORD], "I think it is probably Learning, honestly.")
    score = next(iter(log.samples[0].scores.values()))
    assert score.value == PARSE_ERROR
    assert score.value != "None"
    assert score.metadata["raw_completion"]


def test_every_sample_in_the_draw_is_classified(tmp_path):
    records = [dict(_RECORD, sample_id=f"s{i}", draw_order=i) for i in range(3)]
    log = _run(tmp_path, records, "<answer>Directive</answer>")
    assert len(log.samples) == 3
    assert {s.id for s in log.samples} == {"s0", "s1", "s2"}
    for sample in log.samples:
        assert next(iter(sample.scores.values())).value == "Directive"
