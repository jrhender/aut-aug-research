"""Stratified draw over the OEI corpus, with nesting batches."""

import random
from collections import defaultdict


def draw(rows: list[dict], per_stratum: int, seed: int) -> list[dict]:
    """Draw up to per_stratum rows from each GWA stratum.

    Short strata contribute everything they have and are never backfilled
    from larger ones, because backfilling would reintroduce frequency
    weighting. draw_order round-robins across strata by within-stratum rank,
    so any prefix is itself a roughly balanced stratified sample.
    """
    strata: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        strata[row["gwa_id"]].append(row)

    rng = random.Random(seed)
    selected: dict[str, list[dict]] = {}
    for gwa_id in sorted(strata):
        pool = list(strata[gwa_id])
        rng.shuffle(pool)
        selected[gwa_id] = pool[:per_stratum]

    ordered: list[dict] = []
    for rank in range(per_stratum):
        for gwa_id in sorted(selected):
            if rank < len(selected[gwa_id]):
                ordered.append(dict(selected[gwa_id][rank]))

    for i, row in enumerate(ordered):
        row["draw_order"] = i
    return ordered
