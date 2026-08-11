"""Rank correlation, its bootstrap interval, and the reliability correction.

Hand-rolled rather than pulled from scipy, which is not a dependency of this
project and would be a large one to add for four functions. Tie handling is
average-rank, which matters: AEI publishes shares rounded to two decimals, so
exact ties are common rather than pathological.
"""

import math
import random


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


def bootstrap_ci(
    pairs: list[tuple[float, float]],
    n: int = 2000,
    seed: int = 20260810,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Percentile bootstrap interval, resampling tasks (not conversations).

    The task is the unit of analysis, so the task is the unit resampled.
    Resampling conversations would treat a task's share as certain and
    understate the interval.
    """
    rng = random.Random(seed)
    k = len(pairs)
    estimates = []
    for _ in range(n):
        sample = [pairs[rng.randrange(k)] for _ in range(k)]
        try:
            estimates.append(spearman(sample))
        except ValueError:
            continue
    if not estimates:
        raise ValueError("every bootstrap resample was degenerate")
    estimates.sort()
    lo = estimates[int((alpha / 2) * len(estimates))]
    hi = estimates[min(int((1 - alpha / 2) * len(estimates)), len(estimates) - 1)]
    return lo, hi


def spearman_brown(r: float, factor: float = 2.0) -> float:
    """Step a correlation up from half-length to full-length."""
    return factor * r / (1 + (factor - 1) * r)


def split_half_reliability(halves: list[tuple[float, float]]) -> float:
    """Reliability of the per-task share, from its two half-depth estimates."""
    return spearman_brown(spearman(halves))


def attenuation_corrected(rho: float, reliability: float) -> float:
    """Disattenuate an observed rho for measurement error on our side only.

    AEI publishes no per-task n, so their side's sampling error cannot be
    estimated and is not corrected for. The result is therefore a partial
    correction and an upper bound on how much of the gap is our noise.
    """
    if reliability <= 0:
        raise ValueError(f"reliability must be positive, got {reliability}")
    return rho / math.sqrt(reliability)
