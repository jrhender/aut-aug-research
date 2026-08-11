"""The H2 sampling frame: OEI conversations keyed by primary O*NET task.

Deliberately parallel to `h1.sampler.build_rows`, with one simplification and
one change. The simplification: no O*NET crosswalk. OEI's `task_id` and AEI's
`node_external_id` are the same Task ID space and join directly, so H1's
task -> GWA lookup has no counterpart here. The change: the stratum is the task
itself, because that is the unit H2's hypothesis is about.

Dedupe is imported from `h1.sampler` rather than reimplemented. It is the fix
that cost H1 its first draw, and two copies of it would be two things to keep
right.
"""

from collections import Counter
from collections.abc import Iterable

from h1.sampler import dedupe_by_conversation_hash

# Everything the frame needs, and nothing else. `conversation` is ~97% of the
# corpus on disk and is fetched in pass 2 for selected rows only.
FRAME_COLUMNS = [
    "conversation_hash",
    "turn",
    "model",
    "timestamp",
    "toxic",
    "redacted",
    "matched_tasks_filtered",
]


def build_task_rows(records: list[dict], shard: str) -> tuple[list[dict], dict]:
    """One shard's frame rows, tagged with their primary task."""
    rows: list[dict] = []
    stats = Counter({"total": 0, "no_matched_task": 0, "null_task_id": 0})
    for record in records:
        stats["total"] += 1
        matched = list(record["matched_tasks_filtered"] or [])
        if not matched:
            stats["no_matched_task"] += 1
            continue
        task_id = matched[0].get("task_id")
        if task_id is None:
            stats["null_task_id"] += 1
            continue
        rows.append(
            {
                "conversation_hash": record["conversation_hash"],
                "shard": shard,
                "n_turns": int(record["turn"]),
                "primary_task_id": str(task_id),
                "primary_task_statement": matched[0].get("task_text", ""),
                "n_matched_tasks": len(matched),
                "model": record["model"],
                "timestamp": str(record["timestamp"]),
                "toxic": bool(record["toxic"]),
                "redacted": bool(record["redacted"]),
            }
        )
    stats["mapped"] = len(rows)
    return rows, dict(stats)


def build_frame(
    shard_records: Iterable[tuple[str, list[dict]]]
) -> tuple[list[dict], dict]:
    """Assemble every shard's rows, then dedupe once over the whole frame.

    The dedupe must run after the last shard, never per shard or per batch:
    duplicates span shards, so an early dedupe catches only collisions inside
    one file and lets the majority through silently.
    """
    rows: list[dict] = []
    totals: Counter = Counter()
    for shard_name, records in shard_records:
        got, stats = build_task_rows(records, shard_name)
        rows.extend(got)
        totals.update(stats)
    rows, n_dropped = dedupe_by_conversation_hash(rows)
    totals["duplicate_rows_dropped"] = n_dropped
    totals["mapped"] = len(rows)
    return rows, dict(totals)
