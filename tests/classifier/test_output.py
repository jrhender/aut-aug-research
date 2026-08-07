import json

import pytest

from h1.classifier.output import (
    RECORD_COLUMNS,
    TABLE_COLUMNS,
    run_header,
    write_labels,
)


def _record(sample_id="aaa", label="Learning"):
    return {
        "sample_id": sample_id,
        "label": label,
        "model_id": "anthropic/claude-sonnet-5",
        "prompt_version": "abc123def456",
        "run_id": "run-1",
        "thinking": "the user asks why",
        "raw_completion": "<answer>Learning</answer>",
    }


def _header():
    return run_header(
        model_id="anthropic/claude-sonnet-5",
        model_params={"temperature": 0.0},
        prompt_version="abc123def456",
        renderer_version="1.0.0",
        run_id="run-1",
        draw_sha256="bcf3e812",
        inspect_version="0.3.0",
        h1_version="0.1.0",
    )


def test_table_columns_match_the_harness_schema():
    """These three are the classifier_labels columns in src/h1/db.py.

    `run_id` is half the primary key: the table stores several judge models
    over the same samples (classifier spec section 8.3).
    """
    assert TABLE_COLUMNS == ("sample_id", "run_id", "label")


def test_records_also_carry_the_run_level_fields():
    """Redundant with the header, and checked against it by the importer."""
    assert RECORD_COLUMNS == ("sample_id", "run_id", "label", "model_id", "prompt_version")


def test_writes_a_header_then_one_line_per_record(tmp_path):
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record("aaa"), _record("bbb")])
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert lines[0]["record_type"] == "header"
    assert [line["sample_id"] for line in lines[1:]] == ["aaa", "bbb"]
    assert all(line["record_type"] == "label" for line in lines[1:])


def test_records_carry_every_required_column(tmp_path):
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record()])
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[1])
    for column in RECORD_COLUMNS:
        assert column in record


def test_the_header_names_the_run_its_records_belong_to(tmp_path):
    """A file is one run: the header is that run's `classifier_runs` row."""
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record("aaa"), _record("bbb")])
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert {line["run_id"] for line in lines[1:]} == {lines[0]["run_id"]}


def test_thinking_and_raw_completion_are_retained(tmp_path):
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record()])
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[1])
    assert record["thinking"] == "the user asks why"
    assert record["raw_completion"] == "<answer>Learning</answer>"


def test_refuses_to_overwrite_an_existing_label_set(tmp_path):
    """A label set is evidence. Clobbering one loses its provenance."""
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record()])
    with pytest.raises(FileExistsError):
        write_labels(path, _header(), [_record()])


def test_a_record_missing_a_table_column_fails_loudly(tmp_path):
    path = tmp_path / "classifier_labels.jsonl"
    broken = _record()
    del broken["run_id"]
    with pytest.raises(ValueError, match="run_id"):
        write_labels(path, _header(), [broken])


def test_header_carries_the_provenance_fields():
    header = _header()
    for field in (
        "model_id",
        "model_params",
        "prompt_version",
        "renderer_version",
        "run_id",
        "draw_sha256",
        "inspect_version",
        "h1_version",
        "written_at",
    ):
        assert field in header


def test_creates_the_parent_directory(tmp_path):
    path = tmp_path / "nested" / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record()])
    assert path.is_file()
