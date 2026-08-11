import json

import pytest

from h2.sampler import sample_id, write_sample


def test_sample_id_is_stable_and_seed_dependent():
    a = sample_id("abc", 20260810)
    assert a == sample_id("abc", 20260810)
    assert a != sample_id("abc", 20260805)
    assert len(a) == 16


def test_write_sample_emits_a_header_then_records(tmp_path):
    path = tmp_path / "h2_sample.jsonl"
    write_sample(path, [{"conversation_hash": "a"}], {"seed": 1, "n_selected": 1})
    lines = [json.loads(l) for l in path.read_text().splitlines()]
    assert lines[0]["record_type"] == "header"
    assert lines[0]["seed"] == 1
    assert lines[1]["record_type"] == "sample"
    assert lines[1]["conversation_hash"] == "a"


def test_write_sample_refuses_to_clobber_a_frozen_draw(tmp_path):
    # The draw is a pre-registration artifact. Overwriting one silently would
    # let a re-run replace the file its published hash names.
    path = tmp_path / "h2_sample.jsonl"
    write_sample(path, [], {})
    with pytest.raises(FileExistsError):
        write_sample(path, [], {})
