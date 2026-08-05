from h1.sampler import draw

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
