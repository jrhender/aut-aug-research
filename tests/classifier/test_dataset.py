import json

import pytest

from h1.classifier.dataset import (
    DRAW_PATH,
    DRAW_SHA256,
    METADATA_FIELDS,
    file_sha256,
    load_draw,
    sample_metadata,
)

_HEADER = {"record_type": "header", "seed": 20260805, "n_selected": 2, "n_strata": 1}

_RECORDS = [
    {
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
        "conversation": [{"role": "user", "content": "hi"}],
    },
    {
        "record_type": "sample",
        "sample_id": "bbb",
        "conversation_hash": "h2",
        "shard": "train-00001-of-00041.parquet",
        "n_turns": 1,
        "primary_task_id": "1",
        "primary_task_statement": "Do a thing",
        "gwa_id": "4.A.1.a.2",
        "gwa_name": "Monitoring",
        "n_matched_tasks": 1,
        "model": "gpt-4o-mini",
        "timestamp": "2024-11-26 06:12:57",
        "toxic": False,
        "redacted": False,
        "draw_order": 1,
        "conversation": [{"role": "user", "content": "yo"}],
    },
]


def _write_draw(tmp_path, records=_RECORDS, header=_HEADER):
    path = tmp_path / "sample.jsonl"
    lines = [json.dumps(header)] + [json.dumps(r) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_header_is_separated_from_the_samples(tmp_path):
    path = _write_draw(tmp_path)
    header, records = load_draw(path, expected_sha256=None)
    assert header["seed"] == 20260805
    assert len(records) == 2
    assert all(r["record_type"] == "sample" for r in records)


def test_hash_mismatch_fails_loudly(tmp_path):
    """A label set attributed to the wrong draw is worse than no label set."""
    path = _write_draw(tmp_path)
    with pytest.raises(ValueError, match="sha256"):
        load_draw(path, expected_sha256="0" * 64)


def test_matching_hash_is_accepted(tmp_path):
    path = _write_draw(tmp_path)
    header, records = load_draw(path, expected_sha256=file_sha256(path))
    assert len(records) == 2


def test_a_draw_without_a_header_fails_loudly(tmp_path):
    path = tmp_path / "sample.jsonl"
    path.write_text(json.dumps(_RECORDS[0]) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="header"):
        load_draw(path, expected_sha256=None)


def test_blank_lines_are_ignored(tmp_path):
    path = _write_draw(tmp_path)
    path.write_text(path.read_text(encoding="utf-8") + "\n\n", encoding="utf-8")
    _, records = load_draw(path, expected_sha256=None)
    assert len(records) == 2


def test_sample_metadata_carries_the_covariates():
    metadata = sample_metadata(_RECORDS[0])
    assert set(metadata) == set(METADATA_FIELDS)
    assert metadata["gwa_id"] == "4.A.1.a.1"
    assert metadata["n_turns"] == 2
    assert "conversation" not in metadata


def test_the_real_frozen_draw_loads_at_its_published_hash():
    """The pre-registration anchor. If this fails, the draw moved."""
    header, records = load_draw(DRAW_PATH)
    assert file_sha256(DRAW_PATH) == DRAW_SHA256
    assert len(records) == 296
    assert header["n_selected"] == 296
    assert header["n_strata"] == 37
    assert len({r["sample_id"] for r in records}) == 296
