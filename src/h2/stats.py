"""Rank correlation, its bootstrap interval, and the reliability correction.

Hand-rolled rather than pulled from scipy, which is not a dependency of this
project and would be a large one to add for a handful of functions. Tie handling is
average-rank, which matters: AEI publishes shares rounded to two decimals, so
exact ties are common rather than pathological.
"""

import math
import random
from typing import NamedTuple


def _average_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _pearson(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0 or dy == 0:
        raise ValueError("a side has zero variance; rank correlation is undefined")
    return num / (dx * dy)


def spearman(pairs: list[tuple[float, float]]) -> float:
    """Spearman's rho, with average ranks for ties."""
    if len(pairs) < 2:
        raise ValueError("need at least two pairs")
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    return _pearson(_average_ranks(xs), _average_ranks(ys))


class BootstrapCI(NamedTuple):
    """A percentile bootstrap interval, plus how many resamples it is over.

    `n_skipped` is a count, not a diagnostic to discard: a resample is
    skipped when it comes back degenerate (fewer than two distinct values on
    a side), so the interval is quietly built from fewer than `n` estimates
    whenever it is nonzero. Keeping it on the result lets a caller see that
    rather than assume `n` held.
    """

    lo: float
    hi: float
    n_skipped: int


def _percentile_bootstrap(
    values: list,
    statistic,
    n: int,
    seed: int,
    alpha: float,
) -> BootstrapCI:
    """Resample `values` with replacement `n` times and take a percentile CI.

    Shared by `bootstrap_ci` (statistic=`spearman`, resampling task pairs)
    and the split-half reliability interval (statistic=`split_half_reliability`,
    resampling task halves) -- both are "resample the task, apply a rank
    statistic" and neither needs its own copy of this loop.
    """
    rng = random.Random(seed)
    k = len(values)
    estimates = []
    n_skipped = 0
    for _ in range(n):
        sample = [values[rng.randrange(k)] for _ in range(k)]
        try:
            estimates.append(statistic(sample))
        except ValueError:
            n_skipped += 1
    if not estimates:
        raise ValueError("every bootstrap resample was degenerate")
    estimates.sort()
    m = len(estimates)
    # Order statistics for the alpha/2 and 1-alpha/2 percentiles, 0-indexed.
    # `int(p * m)` is the count of estimates at or below the p-th percentile,
    # so the percentile itself sits at the order statistic one before that
    # count, not at the count's own index -- e.g. among 2000 estimates the
    # 2.5th percentile is the 50th-smallest value, index 49, not index 50.
    lo_idx = max(int((alpha / 2) * m) - 1, 0)
    hi_idx = min(int((1 - alpha / 2) * m) - 1, m - 1)
    return BootstrapCI(estimates[lo_idx], estimates[hi_idx], n_skipped)


def bootstrap_ci(
    pairs: list[tuple[float, float]],
    n: int = 2000,
    seed: int = 20260810,
    alpha: float = 0.05,
) -> BootstrapCI:
    """Percentile bootstrap interval, resampling tasks (not conversations).

    The task is the unit of analysis, so the task is the unit resampled.
    Resampling conversations would treat a task's share as certain and
    understate the interval.
    """
    return _percentile_bootstrap(pairs, spearman, n, seed, alpha)


def spearman_brown(r: float, factor: float = 2.0) -> float:
    """Step a correlation up from half-length to full-length.

    Singular at r = -1/(factor-1) (r = -1 for the default factor of 2), where
    the stepped-up value is undefined rather than merely large. The guard
    below is defensive only: `split_half_reliability`, the sole caller, never
    reaches it because it floors at zero for every r <= 0. Stepping up a
    negative correlation is not a meaningful operation, so callers wanting a
    reliability should go through that function rather than guarding the pole
    themselves.
    """
    denom = 1 + (factor - 1) * r
    if denom <= 0:
        raise ValueError(f"spearman_brown is undefined at r={r}, factor={factor}")
    return factor * r / denom


def split_half_reliability(halves: list[tuple[float, float]]) -> float:
    """Reliability of the per-task share, from its two half-depth estimates.

    Floored at zero, which also bounds the whole function in [0, 1].

    A reliability is a variance ratio and cannot be negative; a negative
    half-correlation is a sampling artifact meaning the two halves found no
    shared signal, and the convention is to report that as zero. Stepping it
    up instead would leave the scale entirely -- a half-correlation of -0.6
    maps to -3.0.

    The floor matters most under bootstrap resampling, where it closes a
    two-sided fault at the Spearman-Brown pole. Raising at exactly r = -1 (the
    only place the formula is singular) made the resample degenerate and
    skipped, truncating the lower tail, while r = -0.999 sailed through at
    -1998.0 and dragged the interval the other way. Flooring removes both: for
    r > 0, `2r/(1+r)` already lies in (0, 1], so no resample can escape the
    scale and none has to be discarded.
    """
    r = spearman(halves)
    return spearman_brown(r) if r > 0 else 0.0


def reliability_ci(
    halves: list[tuple[float, float]],
    n: int = 2000,
    seed: int = 20260810,
    alpha: float = 0.05,
) -> BootstrapCI:
    """Percentile bootstrap interval for the split-half reliability.

    Resamples tasks exactly as `bootstrap_ci` does -- the task is still the
    unit of analysis -- and applies `split_half_reliability` to each
    resample. Design spec 9.2: reporting the ceiling as a bare point
    estimate overclaims, because correcting rho by a noisily estimated
    reliability widens the corrected interval, and that widening has to be
    visible to be accounted for.
    """
    return _percentile_bootstrap(halves, split_half_reliability, n, seed, alpha)


def attenuation_corrected(rho: float, reliability: float) -> float:
    """Disattenuate an observed rho for measurement error on our side only.

    AEI publishes no per-task n, so their side's sampling error cannot be
    estimated and is not corrected for. Correcting only our side gives
    rho_partial = rho_obs / sqrt(reliability_ours) = rho_true *
    sqrt(reliability_AEI), and since reliability_AEI <= 1, rho_partial <=
    rho_true: the result is a partial correction and a LOWER bound on the
    true correlation, not an upper one.
    """
    if reliability <= 0:
        raise ValueError(f"reliability must be positive, got {reliability}")
    return rho / math.sqrt(reliability)
