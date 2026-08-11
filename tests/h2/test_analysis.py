import pytest

from h2.analysis import bucket_of, ceiling, primary, turn_count_profile


def _draw(tasks, per_task, turns=2):
    return [
        {"sample_id": f"{t}-{i}", "primary_task_id": t, "task_rank": i,
         "n_turns": turns}
        for t in tasks
        for i in range(per_task)
    ]


def _labels(draw, fn):
    return {r["sample_id"]: fn(r) for r in draw}


def test_primary_reports_rho_over_the_tasks_present_on_both_sides():
    draw = _draw(["A", "B", "C"], 4)
    # A all augmentation, B half, C all automation.
    plan = {"A": "Learning", "B": None, "C": "Directive"}
    labels = _labels(
        draw,
        lambda r: plan[r["primary_task_id"]]
        or ("Learning" if r["task_rank"] < 2 else "Directive"),
    )
    comparator = {"A": 90.0, "B": 50.0, "C": 10.0, "UNSEEN": 70.0}
    out = primary(labels, draw, comparator, quota=4)
    assert out["n_tasks"] == 3
    assert out["rho"] == pytest.approx(1.0)
    assert "UNSEEN" not in out["per_task"]


def test_primary_drops_tasks_with_no_computable_share():
    draw = _draw(["A", "B"], 2)
    labels = _labels(
        draw, lambda r: "None" if r["primary_task_id"] == "B" else "Learning"
    )
    out = primary(labels, draw, {"A": 90.0, "B": 50.0}, quota=2)
    assert out["n_tasks"] == 1
    assert out["dropped_no_share"] == ["B"]
    # Only one computable task remains, so rho degrades rather than raising:
    # h2.stats.spearman needs at least two pairs.
    assert out["rho"] is None
    assert out["rho_undefined"] == "fewer than two tasks"


def test_primary_honours_the_quota():
    draw = _draw(["A", "B"], 10)
    labels = _labels(
        draw, lambda r: "Learning" if r["task_rank"] < 5 else "Directive"
    )
    out = primary(labels, draw, {"A": 90.0, "B": 50.0}, quota=5)
    assert out["per_task"]["A"]["share"] == pytest.approx(100.0)
    # Both tasks land at 100.0 our-side, so the x-side has zero variance: rho
    # degrades rather than raising out of h2.stats._pearson.
    assert out["rho"] is None
    assert out["rho_undefined"] == "no variance in shares"


def test_primary_returns_a_float_rho_when_the_healthy_path_holds():
    draw = _draw(["A", "B", "C"], 4)
    labels = _labels(
        draw,
        lambda r: "Learning" if r["primary_task_id"] == "A"
        else ("Directive" if r["primary_task_id"] == "C"
              else ("Learning" if r["task_rank"] < 2 else "Directive")),
    )
    comparator = {"A": 95.0, "B": 55.0, "C": 5.0}
    out = primary(labels, draw, comparator, quota=4)
    assert out["n_tasks"] == 3
    assert isinstance(out["rho"], float)
    assert "rho_undefined" not in out


def test_ceiling_splits_each_task_by_rank_parity():
    # Labels vary by task_rank (not just by task), and in a shape chosen so
    # a parity split and a contiguous split disagree: under parity, task B's
    # two halves come out (100, 0) and task C's come out (0, 100) -- opposite
    # to their neighbours -- giving a zero cross-task correlation and hence
    # reliability 0.0. Under a contiguous split every task's two halves are
    # equal to each other (B: 50/50, C: 50/50), which would give a perfect
    # cross-task correlation and reliability 1.0 instead. A test that cannot
    # tell these apart cannot detect a wrong split.
    draw = _draw(["A", "B", "C", "D"], 4)
    pattern = {
        "A": {0: 1, 1: 1, 2: 1, 3: 1},
        "B": {0: 1, 1: 0, 2: 1, 3: 0},
        "C": {0: 0, 1: 1, 2: 0, 3: 1},
        "D": {0: 0, 1: 0, 2: 0, 3: 0},
    }
    labels = _labels(
        draw,
        lambda r: "Learning" if pattern[r["primary_task_id"]][r["task_rank"]] else "Directive",
    )
    out = ceiling(labels, draw, quota=4)
    assert out["n_tasks"] == 4
    assert out["half_correlation"] == pytest.approx(0.0, abs=1e-9)
    assert out["reliability"] == pytest.approx(0.0, abs=1e-9)


def test_ceiling_reports_the_reliability_with_its_own_bootstrap_interval():
    # Design spec 9.2: the ceiling is reported with its own uncertainty, not
    # as a bare point estimate. Task shares vary (A all augmentation, B all
    # automation, C mixed) so both halves have real cross-task variance to
    # bootstrap over.
    draw = _draw(["A", "B", "C"], 6)
    pattern = {
        "A": {i: 1 for i in range(6)},
        "B": {i: 0 for i in range(6)},
        "C": {0: 1, 1: 1, 2: 1, 3: 0, 4: 0, 5: 0},
    }
    labels = _labels(
        draw,
        lambda r: "Learning" if pattern[r["primary_task_id"]][r["task_rank"]] else "Directive",
    )
    out = ceiling(labels, draw, quota=6)
    assert out["reliability_ci95"] is not None
    lo, hi = out["reliability_ci95"]
    assert lo <= out["reliability"] <= hi
    assert isinstance(out["reliability_ci95_n_skipped"], int)


def test_ceiling_reliability_ci_is_none_when_reliability_is_undefined():
    draw = _draw(["A"], 2)
    labels = _labels(draw, lambda r: "None")
    out = ceiling(labels, draw, quota=2)
    assert out["reliability"] is None
    assert out["reliability_ci95"] is None


def test_turn_count_profile_buckets_and_counts():
    draw = (
        _draw(["A"], 2, turns=1)
        + _draw(["B"], 2, turns=3)
        + _draw(["C"], 2, turns=20)
    )
    labels = _labels(draw, lambda r: "Learning")
    out = turn_count_profile(labels, draw)
    assert out["1"]["n"] == 2
    assert out["2-3"]["n"] == 2
    assert out["11+"]["n"] == 2
    assert out["11+"]["augmentation_share"] == pytest.approx(100.0)


def test_level_differences_are_reported_apart_from_rho():
    from h2.analysis import level_differences

    per_task = {
        "A": {"share": 90.0, "aei_share": 80.0},
        "B": {"share": 50.0, "aei_share": 45.0},
        "C": {"share": 10.0, "aei_share": 40.0},
    }
    out = level_differences(per_task)
    assert out["median_abs_pp"] == pytest.approx(10.0)
    assert out["n"] == 3


def test_level_differences_median_is_averaged_on_even_n():
    # diffs sorted: [1, 2, 3, 4]. diffs[len//2] would give 3.0 (the
    # upper-middle element); the true median averages the two middle values,
    # (2 + 3) / 2 = 2.5.
    from h2.analysis import level_differences

    per_task = {
        "A": {"share": 1.0, "aei_share": 0.0},   # |diff| = 1
        "B": {"share": 2.0, "aei_share": 0.0},   # |diff| = 2
        "C": {"share": 3.0, "aei_share": 0.0},   # |diff| = 3
        "D": {"share": 4.0, "aei_share": 0.0},   # |diff| = 4
    }
    out = level_differences(per_task)
    assert out["median_abs_pp"] == pytest.approx(2.5)


def test_bucket_of_raises_for_a_turn_count_below_one():
    with pytest.raises(ValueError):
        bucket_of(0)
