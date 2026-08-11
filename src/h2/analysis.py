"""The H2 test: rank correlation of per-task augmentation share against AEI.

`h1.analysis` is not reused. It compares label sources conversation by
conversation (Cohen's kappa) against the SQLite store; H2's unit is the task,
its statistic is a rank correlation between aggregate shares, and its inputs
are files. Different unit, different statistic, different source.
"""

import statistics

from h1.classifier.parse import PARSE_ERROR
from h1.labels import NONE, bucket
from h2.stats import (
    attenuation_corrected,
    bootstrap_ci,
    reliability_ci,
    spearman,
    split_half_reliability,
)
from h2.shares import task_shares

# Matching scripts/compare_judges.py and h1.classifier.report, so the confound
# profile can be read beside the parse-error and disagreement profiles instead
# of inventing a second bucketing of the same axis.
BUCKETS = ((1, 1, "1"), (2, 3, "2-3"), (4, 10, "4-10"), (11, None, "11+"))


def bucket_of(n_turns: int) -> str:
    for low, high, name in BUCKETS:
        if n_turns >= low and (high is None or n_turns <= high):
            return name
    raise ValueError(f"n_turns must be at least 1, got {n_turns}")


def _undefined_reason(pairs: list[tuple[float, float]]) -> str | None:
    """Why `spearman(pairs)` cannot be computed, or None if it can.

    Checked directly on the values rather than by catching `spearman`'s
    `ValueError`: a caught exception cannot tell "no variance" apart from
    "fewer than two pairs", and the reason string needs to be accurate, not
    just present.
    """
    if len(pairs) < 2:
        return "fewer than two tasks"
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    if all(x == xs[0] for x in xs) or all(y == ys[0] for y in ys):
        return "no variance in shares"
    return None


def primary(
    labels: dict[str, str],
    draw_records: list[dict],
    comparator: dict[str, float],
    quota: int | None = None,
) -> dict:
    """Spearman between our per-task share and AEI's, over the shared tasks."""
    ours = task_shares(labels, draw_records, quota=quota)
    dropped = sorted(t for t, s in ours.items() if s.share is None)
    pairs = []
    per_task = {}
    for task_id, share in sorted(ours.items()):
        if share.share is None or task_id not in comparator:
            continue
        pairs.append((share.share, comparator[task_id]))
        per_task[task_id] = {
            "share": share.share,
            "aei_share": comparator[task_id],
            "n_bucketed": share.n_bucketed,
            "n_none": share.n_none,
            "n_parse_error": share.n_parse_error,
        }
    result = {
        "n_tasks": len(pairs),
        "quota": quota,
        "dropped_no_share": dropped,
        "dropped_not_published": sorted(
            t for t in ours if t not in comparator
        ),
        "per_task": per_task,
    }
    undefined = _undefined_reason(pairs)
    if undefined is not None:
        result["rho"] = None
        result["ci95"] = None
        result["rho_undefined"] = undefined
    else:
        result["rho"] = spearman(pairs)
        boot = bootstrap_ci(pairs)
        result["ci95"] = [boot.lo, boot.hi]
        result["ci95_n_skipped"] = boot.n_skipped
    return result


def ceiling(
    labels: dict[str, str], draw_records: list[dict], quota: int | None = None
) -> dict:
    """Split-half reliability of our own per-task share.

    Halves are taken by rank parity rather than by a contiguous split, so both
    halves are drawn from the same part of each task's shuffled pool. A
    contiguous split would put every low rank in one half, which is only
    harmless because the pool was already shuffled -- parity does not depend on
    that being true.
    """
    even = [r for r in draw_records if r["task_rank"] % 2 == 0]
    odd = [r for r in draw_records if r["task_rank"] % 2 == 1]
    a = task_shares(labels, even, quota=quota)
    b = task_shares(labels, odd, quota=quota)
    halves = [
        (a[t].share, b[t].share)
        for t in sorted(set(a) & set(b))
        if a[t].share is not None and b[t].share is not None
    ]
    result = {"n_tasks": len(halves)}
    undefined = _undefined_reason(halves)
    if undefined is not None:
        result["half_correlation"] = None
        result["reliability"] = None
        result["reliability_undefined"] = undefined
        result["reliability_ci95"] = None
    else:
        result["half_correlation"] = spearman(halves)
        result["reliability"] = split_half_reliability(halves)
        # Design spec 9.2: the ceiling is reported with its own uncertainty,
        # not as a bare point estimate -- disattenuating rho by a noisily
        # estimated reliability widens the corrected interval, and quoting
        # rho_corrected without this would overclaim.
        boot = reliability_ci(halves)
        result["reliability_ci95"] = [boot.lo, boot.hi]
        result["reliability_ci95_n_skipped"] = boot.n_skipped
    return result


def turn_count_profile(labels: dict[str, str], draw_records: list[dict]) -> dict:
    """Augmentation share within each turn-count bucket.

    If the share tracks turn count closely, a high rho is evidence about
    conversation length rather than about collaboration pattern. Counts are
    reported alongside rates because the H2 frame is shallower than H1's on
    this axis (1.61 mean turns against 2.2), so the 11+ bucket is thin exactly
    where Task Iteration and Feedback Loop live.
    """
    out = {name: {"n": 0, "aug": 0, "auto": 0, "none": 0, "parse_error": 0}
           for _, _, name in BUCKETS}
    for record in draw_records:
        label = labels.get(record["sample_id"])
        if label is None:
            continue
        cell = out[bucket_of(record["n_turns"])]
        cell["n"] += 1
        if label == PARSE_ERROR:
            cell["parse_error"] += 1
        elif label == NONE:
            cell["none"] += 1
        elif bucket(label) == "augmentation":
            cell["aug"] += 1
        else:
            cell["auto"] += 1
    for cell in out.values():
        denom = cell["aug"] + cell["auto"]
        cell["augmentation_share"] = (100.0 * cell["aug"] / denom) if denom else None
    return out


def level_differences(per_task: dict) -> dict:
    """Per-task level gaps in percentage points, reported apart from rho.

    H2 is a claim about ordering. A large level gap beside a high rho is a
    coherent result, so these never enter the correlation and are never used to
    rescale either side.
    """
    diffs = sorted(abs(v["share"] - v["aei_share"]) for v in per_task.values())
    if not diffs:
        return {"n": 0, "median_abs_pp": None, "p90_abs_pp": None}
    return {
        "n": len(diffs),
        "median_abs_pp": statistics.median(diffs),
        "p90_abs_pp": diffs[int(0.9 * (len(diffs) - 1))],
        "mean_signed_pp": sum(
            v["share"] - v["aei_share"] for v in per_task.values()
        ) / len(diffs),
    }


def report(
    labels: dict[str, str],
    draw_records: list[dict],
    comparator: dict[str, float],
    quota: int | None = None,
) -> dict:
    """Primary test, ceiling, corrected rho, confound profile, and level gaps."""
    head = primary(labels, draw_records, comparator, quota=quota)
    ceil = ceiling(labels, draw_records, quota=quota)
    head["ceiling"] = ceil
    if head["rho"] is None or ceil["reliability"] is None or ceil["reliability"] <= 0:
        head["rho_corrected"] = None
    else:
        head["rho_corrected"] = attenuation_corrected(head["rho"], ceil["reliability"])
    head["turn_count_profile"] = turn_count_profile(labels, draw_records)
    head["level_differences"] = level_differences(head["per_task"])
    return head
