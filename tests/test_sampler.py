import json

import pytest

from h1.onet import Crosswalk
from h1.sampler import (
    build_frame,
    build_rows,
    dedupe_by_conversation_hash,
    draw,
    project_conversation,
    write_sample,
)

SEED = 20260805


def _rows(counts: dict[str, int]) -> list[dict]:
    return [
        {"sample_id": f"{gwa}-{i}", "gwa_id": gwa}
        for gwa, n in counts.items()
        for i in range(n)
    ]


def test_takes_the_quota_from_each_full_stratum():
    out = draw(_rows({"A": 20, "B": 20}), per_stratum=8, seed=SEED)
    assert len(out) == 16
    per_gwa = {}
    for r in out:
        per_gwa[r["gwa_id"]] = per_gwa.get(r["gwa_id"], 0) + 1
    assert per_gwa == {"A": 8, "B": 8}


def test_short_strata_are_not_backfilled():
    out = draw(_rows({"A": 20, "B": 3}), per_stratum=8, seed=SEED)
    per_gwa = {}
    for r in out:
        per_gwa[r["gwa_id"]] = per_gwa.get(r["gwa_id"], 0) + 1
    assert per_gwa == {"A": 8, "B": 3}
    assert len(out) == 11


def test_draw_order_is_dense_and_sorted():
    out = draw(_rows({"A": 20, "B": 20}), per_stratum=8, seed=SEED)
    assert [r["draw_order"] for r in out] == list(range(16))


def test_prefixes_are_balanced_across_strata():
    out = draw(_rows({"A": 20, "B": 20, "C": 20}), per_stratum=8, seed=SEED)
    first_six = out[:6]
    per_gwa = {}
    for r in first_six:
        per_gwa[r["gwa_id"]] = per_gwa.get(r["gwa_id"], 0) + 1
    assert per_gwa == {"A": 2, "B": 2, "C": 2}


def test_a_smaller_quota_selects_a_subset_of_a_larger_one():
    # Guards the nesting property at the stratum level: raising per_stratum
    # must only ever add rows, never reshuffle which ones were already in.
    rows = _rows({"A": 20, "B": 20, "C": 20})
    small = draw(rows, per_stratum=2, seed=SEED)
    large = draw(rows, per_stratum=6, seed=SEED)

    def by_gwa(out):
        acc = {}
        for r in out:
            acc.setdefault(r["gwa_id"], []).append(r["sample_id"])
        return acc

    small_by, large_by = by_gwa(small), by_gwa(large)
    for gwa, ids in small_by.items():
        assert ids == large_by[gwa][: len(ids)]


def test_ragged_strata_draw_order_density_and_nesting():
    # Sizes deliberately unequal (8, 3, 1) with quotas that straddle a
    # stratum's actual size, so a broken implementation that shuffles
    # after slicing (or otherwise makes per_stratum affect the RNG
    # sequence) would silently break nesting even though every equal-size
    # test in this file still passes.
    rows = _rows({"A": 8, "B": 3, "C": 1})

    out = draw(rows, per_stratum=5, seed=SEED)
    assert [r["draw_order"] for r in out] == list(range(len(out)))
    per_gwa = {}
    for r in out:
        per_gwa[r["gwa_id"]] = per_gwa.get(r["gwa_id"], 0) + 1
    assert per_gwa == {"A": 5, "B": 3, "C": 1}
    assert len(out) == 9

    # B (size 3) is exhausted at both quotas below: min(3, 3) == min(5, 3).
    small = draw(rows, per_stratum=3, seed=SEED)
    large = draw(rows, per_stratum=5, seed=SEED)

    def by_gwa(out):
        acc = {}
        for r in out:
            acc.setdefault(r["gwa_id"], []).append(r["sample_id"])
        return acc

    small_by, large_by = by_gwa(small), by_gwa(large)
    for gwa, ids in small_by.items():
        assert ids == large_by[gwa][: len(ids)]


def test_is_deterministic_under_a_fixed_seed():
    rows = _rows({"A": 20, "B": 20})
    a = [r["sample_id"] for r in draw(rows, per_stratum=8, seed=SEED)]
    b = [r["sample_id"] for r in draw(rows, per_stratum=8, seed=SEED)]
    assert a == b


def test_a_different_seed_gives_a_different_selection():
    rows = _rows({"A": 20, "B": 20})
    a = [r["sample_id"] for r in draw(rows, per_stratum=8, seed=SEED)]
    b = [r["sample_id"] for r in draw(rows, per_stratum=8, seed=SEED + 1)]
    assert a != b


def test_does_not_mutate_the_input_rows():
    rows = _rows({"A": 5})
    draw(rows, per_stratum=8, seed=SEED)
    assert all("draw_order" not in r for r in rows)


def _crosswalk() -> Crosswalk:
    return Crosswalk(
        task_to_gwa={"101": "4.A.3.b.1", "102": "4.A.2.b.2"},
        gwa_names={"4.A.3.b.1": "Interacting With Computers", "4.A.2.b.2": "Thinking Creatively"},
        task_statements={"101": "Debug software.", "102": "Write copy."},
    )


def _task(task_id, text="t"):
    return {"task_id": task_id, "task_text": text}


def _records() -> list[dict]:
    # Shape matches the real corpus: matched_tasks_filtered is a list of
    # {task_id, task_text} structs, not bare ids.
    return [
        {
            "conversation_hash": "h1", "turn": 1, "model": "m",
            "timestamp": "2024-01-01", "toxic": False, "redacted": False,
            "matched_tasks_filtered": [_task("101")],
        },
        {
            "conversation_hash": "h2", "turn": 2, "model": "m",
            "timestamp": "2024-01-01", "toxic": False, "redacted": False,
            "matched_tasks_filtered": [_task("102"), _task("101")],
        },
        {
            "conversation_hash": "h3", "turn": 3, "model": "m",
            "timestamp": "2024-01-01", "toxic": False, "redacted": False,
            "matched_tasks_filtered": [_task("999")],
        },
        {
            "conversation_hash": "h4", "turn": 4, "model": "m",
            "timestamp": "2024-01-01", "toxic": False, "redacted": False,
            "matched_tasks_filtered": [],
        },
    ]


def test_build_rows_maps_primary_task_to_stratum():
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    by_hash = {r["conversation_hash"]: r for r in rows}
    assert by_hash["h1"]["gwa_id"] == "4.A.3.b.1"
    assert by_hash["h1"]["gwa_name"] == "Interacting With Computers"


def test_build_rows_uses_the_first_matched_task_and_counts_the_rest():
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    by_hash = {r["conversation_hash"]: r for r in rows}
    assert by_hash["h2"]["primary_task_id"] == "102"
    assert by_hash["h2"]["gwa_id"] == "4.A.2.b.2"
    assert by_hash["h2"]["n_matched_tasks"] == 2


def test_build_rows_reports_rather_than_hides_unmappable_conversations():
    rows, stats = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    assert {r["conversation_hash"] for r in rows} == {"h1", "h2"}
    assert stats == {"total": 4, "no_matched_task": 1, "unmappable_task": 1, "mapped": 2}


def test_build_rows_tags_the_shard_so_pass_two_can_find_the_row():
    rows, _ = build_rows(_records(), _crosswalk(), shard="s7.parquet")
    assert all(r["shard"] == "s7.parquet" for r in rows)


def test_build_rows_carries_turn_count_and_covariates():
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    by_hash = {r["conversation_hash"]: r for r in rows}
    assert by_hash["h1"]["n_turns"] == 1
    assert by_hash["h1"]["model"] == "m"
    assert by_hash["h1"]["toxic"] is False


def test_build_rows_does_not_read_conversation_text():
    # Pass 1 records carry no conversation key at all; build_rows must cope.
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    assert all("conversation" not in r for r in rows)


def test_project_conversation_keeps_only_role_and_content():
    raw = [
        {
            "role": "user", "content": "hi", "hashed_ip": "abc",
            "header": {"user-agent": "Mozilla"}, "openai_id": "x",
            "usage": {"total_tokens": 5}, "toxic": False,
        },
        {"role": "assistant", "content": "hello", "hashed_ip": "def"},
    ]
    assert project_conversation(raw) == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]


def test_write_sample_emits_a_header_line_then_samples(tmp_path):
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    for i, r in enumerate(rows):
        r["draw_order"] = i
        r["sample_id"] = f"s{i}"
        r["conversation"] = [{"role": "user", "content": "hi"}]
    out = tmp_path / "sample.jsonl"
    write_sample(out, rows, header={"seed": 20260805})

    lines = [json.loads(line) for line in out.read_text().splitlines()]
    assert lines[0]["record_type"] == "header"
    assert lines[0]["seed"] == 20260805
    assert all(line["record_type"] == "sample" for line in lines[1:])
    assert len(lines) == len(rows) + 1


def test_write_sample_refuses_to_overwrite(tmp_path):
    out = tmp_path / "sample.jsonl"
    out.write_text("existing\n")
    with pytest.raises(FileExistsError):
        write_sample(out, [], header={})


def _hash_rows(hashes: list[str]) -> list[dict]:
    return [{"conversation_hash": h, "val": i} for i, h in enumerate(hashes)]


def test_dedupe_keeps_the_first_occurrence_and_preserves_order():
    rows = _hash_rows(["a", "b", "a", "c", "b", "a"])
    deduped, _ = dedupe_by_conversation_hash(rows)
    assert [r["conversation_hash"] for r in deduped] == ["a", "b", "c"]
    assert [r["val"] for r in deduped] == [0, 1, 3]


def test_dedupe_reports_the_number_of_dropped_rows():
    rows = _hash_rows(["a", "b", "a", "c", "b", "a"])
    _, n_dropped = dedupe_by_conversation_hash(rows)
    assert n_dropped == 3


def test_dedupe_does_not_mutate_the_input_rows():
    rows = _hash_rows(["a", "b", "a"])
    original = [dict(r) for r in rows]
    dedupe_by_conversation_hash(rows)
    assert rows == original


def test_dedupe_leaves_distinct_hashes_untouched():
    rows = _hash_rows(["a", "b", "c"])
    deduped, n_dropped = dedupe_by_conversation_hash(rows)
    assert deduped == rows
    assert n_dropped == 0


def test_build_frame_dedupes_once_across_all_shards_not_per_shard():
    # The bug this guards against: dedupe called per-shard (or per-batch)
    # inside the accumulation loop instead of once over the fully-assembled
    # frame. A per-shard dedupe cannot see this cross-shard duplicate at
    # all, so it would report duplicate_rows_dropped == 0 and keep both
    # rows -- silently reintroducing the frequency weighting the fix exists
    # to remove. This test only passes if dedupe runs after every shard's
    # records have been accumulated.
    cw = _crosswalk()
    shard1 = (
        "s1.parquet",
        [
            {
                "conversation_hash": "hdup", "turn": 1, "model": "m",
                "timestamp": "2024-01-01", "toxic": False, "redacted": False,
                "matched_tasks_filtered": [_task("101")],
            },
        ],
    )
    shard2 = (
        "s2.parquet",
        [
            {
                "conversation_hash": "hdup", "turn": 2, "model": "m",
                "timestamp": "2024-01-02", "toxic": False, "redacted": False,
                "matched_tasks_filtered": [_task("101")],
            },
            {
                "conversation_hash": "hunique", "turn": 3, "model": "m",
                "timestamp": "2024-01-03", "toxic": False, "redacted": False,
                "matched_tasks_filtered": [_task("102")],
            },
        ],
    )
    rows, stats = build_frame([shard1, shard2], cw)

    assert stats["duplicate_rows_dropped"] == 1
    assert len(rows) == 2
    by_hash = {r["conversation_hash"]: r for r in rows}
    # First occurrence (shard1) wins, not shard2's later duplicate.
    assert by_hash["hdup"]["shard"] == "s1.parquet"
    assert by_hash["hdup"]["timestamp"] == "2024-01-01"
