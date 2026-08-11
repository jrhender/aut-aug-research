from h2.draw import draw, eligible_tasks


def _rows(counts: dict[str, int]) -> list[dict]:
    return [
        {"conversation_hash": f"{task}-{i}", "primary_task_id": task}
        for task, n in counts.items()
        for i in range(n)
    ]


def _per_task(rows):
    out = {}
    for r in rows:
        out[r["primary_task_id"]] = out.get(r["primary_task_id"], 0) + 1
    return out


def test_tasks_below_the_floor_are_excluded_entirely():
    out = draw(_rows({"A": 30, "B": 24}), floor=25, cap=50)
    assert _per_task(out) == {"A": 30}


def test_depth_is_capped_but_not_padded():
    out = draw(_rows({"A": 80, "B": 30}), floor=25, cap=50)
    assert _per_task(out) == {"A": 50, "B": 30}


def test_short_tasks_are_never_backfilled_from_long_ones():
    out = draw(_rows({"A": 80, "B": 26}), floor=25, cap=50)
    assert _per_task(out)["B"] == 26


def test_draw_order_is_dense():
    out = draw(_rows({"A": 30, "B": 30}), floor=25, cap=50)
    assert [r["draw_order"] for r in out] == list(range(len(out)))


def test_the_first_k_per_task_form_a_literal_prefix():
    # The primary analysis is equal-quota k=25 over every task. Round-robin by
    # within-task rank is what makes that a prefix of the file rather than a
    # filter over it.
    out = draw(_rows({"A": 40, "B": 40, "C": 40}), floor=25, cap=50)
    prefix = out[: 3 * 25]
    assert _per_task(prefix) == {"A": 25, "B": 25, "C": 25}
    assert all(r["task_rank"] < 25 for r in prefix)


def test_raising_the_cap_only_appends_within_each_task():
    # Per-task seeding exists so that changing the cap -- or the task list --
    # cannot reshuffle a task's ordering. A shared RNG walked over sorted tasks
    # would fail this.
    small = draw(_rows({"A": 80, "B": 80}), floor=25, cap=30)
    large = draw(_rows({"A": 80, "B": 80}), floor=25, cap=50)
    for task in ("A", "B"):
        s = [r["conversation_hash"] for r in small if r["primary_task_id"] == task]
        l = [r["conversation_hash"] for r in large if r["primary_task_id"] == task]
        assert l[: len(s)] == s


def test_adding_a_task_does_not_reshuffle_the_others():
    before = draw(_rows({"A": 40}), floor=25, cap=50)
    after = draw(_rows({"A": 40, "ZZ": 40}), floor=25, cap=50)
    a_before = [r["conversation_hash"] for r in before]
    a_after = [r["conversation_hash"] for r in after if r["primary_task_id"] == "A"]
    assert a_before == a_after


def test_the_draw_is_reproducible():
    rows = _rows({"A": 40, "B": 40})
    assert [r["conversation_hash"] for r in draw(rows, 25, 50)] == [
        r["conversation_hash"] for r in draw(rows, 25, 50)
    ]


def test_the_shuffle_is_pinned_to_known_values():
    # The draw is a pre-registration artifact whose SHA-256 is published, so
    # its ordering must not move under us. `random.Random(f"{seed}:{task_id}")`
    # seeds from SHA-512 of the string rather than hash(), so PYTHONHASHSEED
    # cannot reach it -- verified across processes at seeds 0 and 12345. This
    # pins that: a change to Python's string seeding, or to the seed format,
    # fails here rather than silently producing a different draw.
    rows = _rows({"A": 40})
    assert [r["conversation_hash"] for r in draw(rows)][:6] == [
        "A-1", "A-23", "A-5", "A-8", "A-12", "A-16",
    ]


def test_eligible_tasks_intersects_the_floor_with_the_published_set():
    rows = _rows({"A": 30, "B": 24, "C": 30})
    assert eligible_tasks(rows, published={"A", "B"}, floor=25) == {"A"}
