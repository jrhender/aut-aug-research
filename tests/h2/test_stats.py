import pytest

from h2.stats import (
    attenuation_corrected,
    bootstrap_ci,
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
    lo, hi = bootstrap_ci(pairs, n=500, seed=1)
    assert lo <= spearman(pairs) <= hi


def test_bootstrap_ci_is_reproducible():
    pairs = [(i, i + (i % 3)) for i in range(40)]
    assert bootstrap_ci(pairs, n=200, seed=7) == bootstrap_ci(pairs, n=200, seed=7)


def test_spearman_brown_steps_a_half_length_correlation_up():
    assert spearman_brown(0.5) == pytest.approx(2 / 3)
    assert spearman_brown(1.0) == pytest.approx(1.0)


def test_split_half_reliability_is_the_stepped_up_half_correlation():
    # Use a fixture with rank inversion: one pair swaps x,y order.
    # Spearman's rho = 0.6 (x=[1,2,3,4], y ranks=[2,1,4,3]; correlation = 3/5)
    # Spearman-Brown(0.6) = 2*0.6/(1+0.6) = 1.2/1.6 = 0.75
    halves = [(1.0, 2.0), (2.0, 1.0), (3.0, 4.0), (4.0, 3.0)]
    assert split_half_reliability(halves) == pytest.approx(0.75)


def test_attenuation_correction_divides_by_the_root_of_reliability():
    assert attenuation_corrected(0.6, 0.9) == pytest.approx(0.6 / 0.9**0.5)


def test_attenuation_correction_refuses_a_non_positive_reliability():
    # A reliability at or below zero means the instrument measured nothing;
    # dividing by it would manufacture a correlation out of noise.
    with pytest.raises(ValueError):
        attenuation_corrected(0.6, 0.0)
