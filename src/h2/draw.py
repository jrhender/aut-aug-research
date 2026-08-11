"""The H2 draw: every eligible task contributes min(depth, cap) conversations.

Two departures from `h1.sampler.draw`, both deliberate.

Per-task RNG seeding. H1 walks one `random.Random(seed)` over sorted strata, so
each stratum's shuffle depends on how many were shuffled before it -- revising
the floor, or the task list, reshuffles everything. Seeding per task makes each
task's ordering independent and stable, which is what makes the nesting below
hold and lets the floor be reconsidered without invalidating the draw.

Round-robin by within-task rank. H1 round-robins so a rater stopping partway
still holds a balanced sample. There is no human in H2's loop; here it makes the
equal-quota k analyses literal prefixes of the file, and leaves a task-balanced
partial log if a run dies -- and there is no resume.
"""

import random
from collections import defaultdict

FLOOR = 25
CAP = 50
SEED = 20260810


def eligible_tasks(rows: list[dict], published: set[str], floor: int = FLOOR) -> set[str]:
    """Tasks with at least `floor` conversations that AEI also publishes."""
    depth: dict[str, int] = defaultdict(int)
    for row in rows:
        depth[row["primary_task_id"]] += 1
    return {t for t, n in depth.items() if n >= floor and t in published}


def draw(
    rows: list[dict], floor: int = FLOOR, cap: int = CAP, seed: int = SEED
) -> list[dict]:
    """Draw min(depth, cap) from every task with at least `floor` candidates.

    A task short of the cap contributes what it has and is never topped up from
    another task; backfilling would reintroduce the frequency weighting the
    frame dedupe exists to remove.
    """
    by_task: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_task[row["primary_task_id"]].append(row)

    selected: dict[str, list[dict]] = {}
    for task_id in sorted(by_task):
        pool = list(by_task[task_id])
        if len(pool) < floor:
            continue
        random.Random(f"{seed}:{task_id}").shuffle(pool)
        selected[task_id] = pool[:cap]

    ordered: list[dict] = []
    for rank in range(cap):
        for task_id in sorted(selected):
            if rank < len(selected[task_id]):
                row = dict(selected[task_id][rank])
                row["task_rank"] = rank
                ordered.append(row)

    for i, row in enumerate(ordered):
        row["draw_order"] = i
    return ordered
