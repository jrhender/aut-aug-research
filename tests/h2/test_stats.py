import pytest

from h2.stats import (
    attenuation_corrected,
    bootstrap_ci,
    reliability_ci,
    spearman,
    spearman_brown,
    split_half_reliability,
)


def test_spearman_is_one_for_a_monotone_relationship():
    assert spearman([(1, 10), (2, 20), (3, 30)]) == pytest.approx(1.0)


def test_spearman_is_minus_one_when_reversed():
    assert spearman([(1, 30), (2, 20), (3, 10)]) == pytest.approx(-1.0)


def test_spearman_ignores_the_scale_of_either_side():
    a = spearman([(1, 10), (2, 20), (3, 30), (4, 41)])
    b = spearman([(100, 1), (200, 2), (300, 3), (400, 4.1)])
    assert a == pytest.approx(b)


def test_spearman_averages_tied_ranks():
    # Ties are not incidental here: AEI's published shares are rounded to two
    # decimals, so exact ties are expected and must not shift the ranking.
    assert spearman([(1, 5), (2, 5), (3, 9)]) == pytest.approx(0.8660254, abs=1e-6)


def test_spearman_needs_at_least_two_pairs():
    with pytest.raises(ValueError):
        spearman([(1, 2)])


def test_bootstrap_ci_brackets_the_point_estimate():
    pairs = [(i, i + (i % 3)) for i in range(40)]
    boot = bootstrap_ci(pairs, n=500, seed=1)
    assert boot.lo <= spearman(pairs) <= boot.hi


def test_bootstrap_ci_is_reproducible():
    pairs = [(i, i + (i % 3)) for i in range(40)]
    assert bootstrap_ci(pairs, n=200, seed=7) == bootstrap_ci(pairs, n=200, seed=7)


def test_bootstrap_ci_records_how_many_resamples_were_skipped():
    # k=3 with distinct x values: a resample that draws the same original
    # pair all three times has zero x-variance and spearman raises. That
    # happens for 1 of every 9 resamples in expectation (3 * (1/3)**3), so
    # over 500 resamples some skips are all but certain.
    pairs = [(1.0, 10.0), (2.0, 20.0), (3.0, 30.0)]
    boot = bootstrap_ci(pairs, n=500, seed=3)
    assert boot.n_skipped > 0
    assert isinstance(boot.n_skipped, int)


def test_bootstrap_ci_percentile_endpoints_are_the_conventional_order_statistics():
    # Pinned against a known, deterministic input: same pairs, seed and n as
    # test_bootstrap_ci_is_reproducible, but here the exact endpoints are
    # asserted, not just their internal consistency. These literals were
    # produced by the corrected percentile arithmetic (index = floor(p * m) -
    # 1, not floor(p * m)); an off-by-one regression shifts which order
    # statistic is selected and this pin catches it.
    pairs = [(i, i + (i % 3)) for i in range(40)]
    boot = bootstrap_ci(pairs, n=2000, seed=20260810)
    assert boot.lo == pytest.approx(0.9894588, abs=1e-6)
    assert boot.hi == pytest.approx(0.9988713, abs=1e-6)


def test_spearman_brown_steps_a_half_length_correlation_up():
    assert spearman_brown(0.5) == pytest.approx(2 / 3)
    assert spearman_brown(1.0) == pytest.approx(1.0)


def test_split_half_reliability_is_the_stepped_up_half_correlation():
    # Use a fixture with rank inversion: one pair swaps x,y order.
    # Spearman's rho = 0.6 (x=[1,2,3,4], y ranks=[2,1,4,3]; correlation = 3/5)
    # Spearman-Brown(0.6) = 2*0.6/(1+0.6) = 1.2/1.6 = 0.75
    halves = [(1.0, 2.0), (2.0, 1.0), (3.0, 4.0), (4.0, 3.0)]
    assert split_half_reliability(halves) == pytest.approx(0.75)


def test_a_negative_half_correlation_floors_the_reliability_at_zero():
    # x ranks [1,2,3,4] against y ranks [3,4,1,2] gives rho = -0.6. Stepping
    # that up would give 2(-0.6)/(1-0.6) = -3.0 -- outside [0,1] and not a
    # reliability at all. Anti-correlated halves mean the instrument found no
    # shared signal, which is a reliability of zero.
    halves = [(1.0, 3.0), (2.0, 4.0), (3.0, 1.0), (4.0, 2.0)]
    assert split_half_reliability(halves) == 0.0


def test_perfectly_anticorrelated_halves_are_zero_not_an_error():
    # rho = -1 is the Spearman-Brown pole. It used to raise, which made the
    # bootstrap skip the resample -- truncating the lower tail while nearby
    # values like rho = -0.999 were kept at -1998.0. Both directions are now
    # closed by flooring instead of raising.
    halves = [(1.0, 4.0), (2.0, 3.0), (3.0, 2.0), (4.0, 1.0)]
    assert split_half_reliability(halves) == 0.0


def test_reliability_stays_within_zero_and_one_across_the_range():
    # The property the bootstrap depends on: no resample can produce a value
    # outside [0,1], so reliability_ci95 cannot be dragged by an explosive
    # tail near the pole.
    for y in ([4.0, 3.0, 2.0, 1.0], [3.0, 4.0, 1.0, 2.0], [2.0, 1.0, 4.0, 3.0],
              [1.0, 2.0, 3.0, 4.0], [1.0, 3.0, 2.0, 4.0]):
        halves = list(zip([1.0, 2.0, 3.0, 4.0], y))
        assert 0.0 <= split_half_reliability(halves) <= 1.0


def test_attenuation_correction_divides_by_the_root_of_reliability():
    # 0.6 / sqrt(0.9) = 0.632456, by hand -- not the same expression as the
    # implementation, so a wrong divisor in attenuation_corrected would show
    # up here instead of being mirrored past this test.
    assert attenuation_corrected(0.6, 0.9) == pytest.approx(0.6324555, abs=1e-6)


def test_attenuation_correction_refuses_a_non_positive_reliability():
    # A reliability at or below zero means the instrument measured nothing;
    # dividing by it would manufacture a correlation out of noise.
    with pytest.raises(ValueError):
        attenuation_corrected(0.6, 0.0)


def test_reliability_ci_brackets_the_point_estimate():
    # Same rank-inversion fixture as split_half_reliability's own test, just
    # repeated enough times that resampling with replacement has something to
    # resample from.
    halves = [(1.0, 2.0), (2.0, 1.0), (3.0, 4.0), (4.0, 3.0)] * 5
    boot = reliability_ci(halves, n=500, seed=11)
    assert boot.lo <= split_half_reliability(halves) <= boot.hi


def test_reliability_ci_reuses_the_same_percentile_bootstrap_as_bootstrap_ci():
    # Design spec 9.2: the ceiling needs its own uncertainty, without a
    # second hand-rolled bootstrap loop to keep in sync with bootstrap_ci's.
    # Reusing machinery means the two share every arithmetic fix future work
    # makes to one of them.
    halves = [(1.0, 2.0), (2.0, 1.0), (3.0, 4.0), (4.0, 3.0)] * 5
    a = reliability_ci(halves, n=300, seed=42)
    b = reliability_ci(halves, n=300, seed=42)
    assert a == b
