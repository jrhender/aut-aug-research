from h2.frame import build_frame, build_task_rows


def _record(h, task_id, turn=2, n_matched=1):
    matched = [] if task_id is None else [
        {"task_id": task_id, "task_text": f"statement {task_id}"}
    ] * n_matched
    return {
        "conversation_hash": h,
        "turn": turn,
        "model": "gpt-4.1-mini",
        "timestamp": "2025-05-03",
        "toxic": False,
        "redacted": False,
        "matched_tasks_filtered": matched,
    }


def test_keys_rows_on_the_primary_task_id():
    rows, _ = build_task_rows([_record("a", "18924")], "train-00000")
    assert rows[0]["primary_task_id"] == "18924"
    assert rows[0]["shard"] == "train-00000"
    assert rows[0]["n_turns"] == 2


def test_uses_the_first_matched_task_as_primary():
    rec = _record("a", "111")
    rec["matched_tasks_filtered"] = [
        {"task_id": "111", "task_text": "first"},
        {"task_id": "222", "task_text": "second"},
    ]
    rows, _ = build_task_rows([rec], "s")
    assert rows[0]["primary_task_id"] == "111"
    assert rows[0]["n_matched_tasks"] == 2


def test_counts_rows_with_no_matched_task_without_hiding_them():
    rows, stats = build_task_rows([_record("a", None), _record("b", "1")], "s")
    assert len(rows) == 1
    assert stats["no_matched_task"] == 1
    assert stats["total"] == 2
    assert stats["mapped"] == 1


def test_counts_a_null_task_id_separately():
    rec = _record("a", "x")
    rec["matched_tasks_filtered"] = [{"task_id": None, "task_text": "t"}]
    rows, stats = build_task_rows([rec], "s")
    assert rows == []
    assert stats["null_task_id"] == 1


def test_build_frame_dedupes_across_shards():
    # The same conversation_hash in two different shards must collapse to one
    # row. A per-shard dedupe would keep both and hand that conversation twice
    # the selection probability of a unique one.
    stream = [
        ("shard-a", [_record("dup", "1"), _record("x", "1")]),
        ("shard-b", [_record("dup", "1"), _record("y", "2")]),
    ]
    rows, stats = build_frame(stream)
    assert [r["conversation_hash"] for r in rows] == ["dup", "x", "y"]
    assert stats["duplicate_rows_dropped"] == 1
    assert stats["total"] == 4
