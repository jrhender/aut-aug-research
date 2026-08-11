from h2.shares import task_shares


def _draw(task, n, start=0):
    return [
        {
            "sample_id": f"{task}-{i}",
            "primary_task_id": task,
            "task_rank": i,
            "n_turns": 2,
        }
        for i in range(start, start + n)
    ]


def test_share_is_augmentation_over_the_non_none_denominator():
    draw = _draw("A", 4)
    labels = {
        "A-0": "Learning",  # augmentation
        "A-1": "Validation",  # augmentation
        "A-2": "Directive",  # automation
        "A-3": "None",  # excluded from the denominator
    }
    out = task_shares(labels, draw)["A"]
    assert out.share == 200 / 3
    assert out.n_bucketed == 3
    assert out.n_none == 1


def test_parse_errors_are_excluded_and_counted():
    draw = _draw("A", 3)
    labels = {"A-0": "Learning", "A-1": "Directive", "A-2": "parse_error"}
    out = task_shares(labels, draw)["A"]
    assert out.n_parse_error == 1
    assert out.n_bucketed == 2
    assert out.share == 50.0


def test_a_task_with_no_bucketable_label_has_no_share():
    draw = _draw("A", 2)
    labels = {"A-0": "None", "A-1": "None"}
    out = task_shares(labels, draw)["A"]
    assert out.share is None
    assert out.n_none == 2


def test_quota_truncates_each_task_to_its_first_k_by_rank():
    # The primary analysis is equal-quota k=25 across every task; this is how a
    # deeper draw is read down to it without redrawing.
    draw = _draw("A", 10)
    labels = {f"A-{i}": ("Learning" if i < 5 else "Directive") for i in range(10)}
    assert task_shares(labels, draw, quota=5)["A"].share == 100.0
    assert task_shares(labels, draw)["A"].share == 50.0


def test_quota_truncates_by_rank_not_by_list_position():
    # The caller's ordering must not change the answer: a draw read back from
    # disk, or filtered, can arrive in any order and still means the same thing.
    draw = list(reversed(_draw("A", 10)))
    labels = {f"A-{i}": ("Learning" if i < 5 else "Directive") for i in range(10)}
    assert task_shares(labels, draw, quota=5)["A"].share == 100.0


def test_missing_labels_are_not_counted_as_anything():
    draw = _draw("A", 3)
    labels = {"A-0": "Learning", "A-1": "Directive"}
    out = task_shares(labels, draw)["A"]
    assert out.n_total == 3
    assert out.n_bucketed == 2


def test_every_task_gets_its_own_share():
    draw = _draw("A", 2) + _draw("B", 2)
    labels = {"A-0": "Learning", "A-1": "Learning", "B-0": "Directive", "B-1": "Directive"}
    out = task_shares(labels, draw)
    assert out["A"].share == 100.0
    assert out["B"].share == 0.0
