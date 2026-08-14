"""Two checks on what the per-task share is actually measuring.

Both are exploratory follow-ups, run after the work-activity figure raised the
question of why between-group agreement exceeds within-group agreement. The
turn-count check is the one exception: spec 9.4 pre-registers it.

**Turn count.** If conversation length alone recovers the label, then a
correlation between two sources is evidence about how long their conversations
run, not about collaboration pattern. Reported as the bucket profile and as the
rank correlation between a task's mean turn count and its share.

**Reliability decomposition.** Splits our own measurement error three ways --
whole task, between work activities, within them -- by halving each task's
conversations on rank parity and correlating the halves. This separates "the
two sources disagree" from "we cannot measure it": a component with high
reliability and no correlation is a real disagreement, one with low reliability
is an absence of evidence.

Note what the split-half cannot see. Both halves of a task carry the same
task assignment, so this measures the stability of a share *given* the mapping,
never whether OEI and AEI mapped the same conversations to the same task. Spec
11 names that divergence; spec 9.3's concordance subset is its sensitivity and
is not implemented here.

Emits:
  out/turn_count_profile.csv        share by turn-count bucket, two scopes
  out/turn_count_correlations.csv   turn count against each source's share
  out/reliability_decomposition.csv split-half reliability by component
"""

import argparse
import csv
import json
import math
import statistics as st
from collections import defaultdict
from pathlib import Path

from h1.classifier.dataset import load_draw
from h1.classifier.parse import PARSE_ERROR
from h1.labels import NONE, bucket
from h2.analysis import bucket_of
from h2.shares import load_labels
from h2.stats import bootstrap_ci, spearman, spearman_brown

QUOTA = 25


def share_of(labels: list[str]) -> float | None:
    """Augmentation share over the bucketed labels, AEI's denominator."""
    buckets = [bucket(x) for x in labels if x not in (PARSE_ERROR, NONE)]
    kept = [b for b in buckets if b in ("automation", "augmentation")]
    if not kept:
        return None
    return 100.0 * sum(1 for b in kept if b == "augmentation") / len(kept)


def profile_rows(labels: dict, records: list[dict]) -> list[dict]:
    """Bucket profile at both scopes.

    `h2.analysis.turn_count_profile` walks every drawn record, while the
    pre-registered primary rho uses only `task_rank < 25`. Both are reported
    rather than one silently standing in for the other.
    """
    rows = []
    for scope, keep in (("full_draw", None), (f"quota_{QUOTA}", QUOTA)):
        cells: dict[str, dict] = defaultdict(
            lambda: {"n": 0, "aug": 0, "auto": 0, "none": 0, "parse_error": 0}
        )
        for record in records:
            if keep is not None and record["task_rank"] >= keep:
                continue
            label = labels.get(record["sample_id"])
            if label is None:
                continue
            cell = cells[bucket_of(record["n_turns"])]
            cell["n"] += 1
            if label == PARSE_ERROR:
                cell["parse_error"] += 1
            elif label == NONE:
                cell["none"] += 1
            elif bucket(label) == "augmentation":
                cell["aug"] += 1
            else:
                cell["auto"] += 1
        for name in ("1", "2-3", "4-10", "11+"):
            cell = cells[name]
            denom = cell["aug"] + cell["auto"]
            rows.append(
                {
                    "scope": scope,
                    "turns_bucket": name,
                    "n": cell["n"],
                    "augmentation": cell["aug"],
                    "automation": cell["auto"],
                    "none": cell["none"],
                    "parse_error": cell["parse_error"],
                    "augmentation_share": round(100.0 * cell["aug"] / denom, 2) if denom else "",
                }
            )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--labels",
        default="out/h2_labels__openrouter-openai-gpt-5.6-luna__ee587f1ca019.jsonl",
    )
    ap.add_argument("--sample", default="out/h2_sample.jsonl")
    ap.add_argument("--chart-data", default="out/h2_slopegraph.json")
    ap.add_argument("--out-profile", default="out/turn_count_profile.csv")
    ap.add_argument("--out-correlations", default="out/turn_count_correlations.csv")
    ap.add_argument("--out-reliability", default="out/reliability_decomposition.csv")
    args = ap.parse_args()

    _, labels = load_labels(args.labels)
    _, records = load_draw(args.sample, expected_sha256=None)
    chart = json.loads(Path(args.chart_data).read_text())
    tasks = {t["id"]: t for t in chart["tasks"]}
    gwa_of = {t["id"]: t["gwa"] for t in chart["tasks"]}
    group_mean = {g["gwa"]: g for g in chart["groups"]}

    def write(path: str, rows: list[dict]) -> None:
        with Path(path).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    write(args.out_profile, profile_rows(labels, records))

    # --- turn count against each source's share -------------------------- #
    turns: dict[str, list[int]] = defaultdict(list)
    halves: dict[str, tuple[list[str], list[str]]] = defaultdict(lambda: ([], []))
    for record in records:
        if record["task_rank"] >= QUOTA:
            continue
        task = record["primary_task_id"]
        turns[task].append(record["n_turns"])
        label = labels.get(record["sample_id"])
        if label is not None:
            halves[task][record["task_rank"] % 2].append(label)

    mean_turns = {t: st.mean(v) for t, v in turns.items() if t in tasks}
    by_gwa_turns: dict[str, list[float]] = defaultdict(list)
    for task, m in mean_turns.items():
        by_gwa_turns[gwa_of[task]].append(m)
    gwa_turns = {g: st.mean(v) for g, v in by_gwa_turns.items()}

    corr_rows = []
    for level, x, ys in (
        (
            "task",
            mean_turns,
            {"wildchat_share": lambda t: tasks[t]["ours"], "aei_share": lambda t: tasks[t]["aei"]},
        ),
        (
            "work_activity",
            gwa_turns,
            {
                "wildchat_share": lambda g: group_mean[g]["ours"],
                "aei_share": lambda g: group_mean[g]["aei"],
            },
        ),
    ):
        for name, getter in ys.items():
            pairs = [(x[k], getter(k)) for k in sorted(x)]
            lo, hi, _ = bootstrap_ci(pairs)
            corr_rows.append(
                {
                    "level": level,
                    "x": "mean_n_turns",
                    "y": name,
                    "n": len(pairs),
                    "spearman_rho": round(spearman(pairs), 4),
                    "ci95_low": round(lo, 4),
                    "ci95_high": round(hi, 4),
                }
            )
    write(args.out_correlations, corr_rows)

    # --- reliability decomposition --------------------------------------- #
    split = []
    for task, (even, odd) in halves.items():
        a, b = share_of(even), share_of(odd)
        if a is not None and b is not None and task in tasks:
            split.append((task, gwa_of[task], a, b))

    by_gwa_halves: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for task, gwa, a, b in split:
        by_gwa_halves[gwa].append((a, b))

    task_halves = [(a, b) for _, _, a, b in split]
    between_halves = [
        (st.mean(p[0] for p in v), st.mean(p[1] for p in v)) for v in by_gwa_halves.values()
    ]
    within_halves = []
    for members in by_gwa_halves.values():
        if len(members) < 2:
            continue
        ma, mb = st.mean(p[0] for p in members), st.mean(p[1] for p in members)
        within_halves += [(p[0] - ma, p[1] - mb) for p in members]

    # The observed correlations these reliabilities correct, recomputed here so
    # the table cannot drift from the numbers it is describing.
    task_obs = [(t["ours"], t["aei"]) for t in chart["tasks"]]
    between_obs = [(g["ours"], g["aei"]) for g in chart["groups"]]
    by_gwa_tasks: dict[str, list[dict]] = defaultdict(list)
    for t in chart["tasks"]:
        by_gwa_tasks[t["gwa"]].append(t)
    within_obs = []
    for members in by_gwa_tasks.values():
        if len(members) < 2:
            continue
        mo = st.mean(t["ours"] for t in members)
        ma = st.mean(t["aei"] for t in members)
        within_obs += [(t["ours"] - mo, t["aei"] - ma) for t in members]

    rel_rows = []
    for component, hpairs, opairs, unit in (
        ("task", task_halves, task_obs, "tasks"),
        ("between_work_activities", between_halves, between_obs, "work activities"),
        ("within_work_activities", within_halves, within_obs, "tasks (centred)"),
    ):
        half_r = spearman(hpairs)
        lo, hi, _ = bootstrap_ci(hpairs)
        rel = spearman_brown(half_r) if half_r > 0 else 0.0
        obs = spearman(opairs)
        rel_rows.append(
            {
                "component": component,
                "unit": unit,
                "n_units": len(hpairs),
                "half_correlation": round(half_r, 4),
                "half_ci95_low": round(lo, 4),
                "half_ci95_high": round(hi, 4),
                "reliability": round(rel, 4),
                "observed_rho": round(obs, 4),
                "corrected_rho": round(obs / math.sqrt(rel), 4) if rel > 0 else "",
            }
        )
    write(args.out_reliability, rel_rows)

    for row in rel_rows:
        print(
            f"  {row['component']:<24} n={row['n_units']:<5} "
            f"reliability={row['reliability']:.3f}  observed={row['observed_rho']:+.4f}  "
            f"corrected={row['corrected_rho']}"
        )
    print()
    for row in corr_rows:
        print(f"  {row['level']:<14} turns vs {row['y']:<16} rho={row['spearman_rho']:+.3f}")
    print(f"\n-> {args.out_profile}\n-> {args.out_correlations}\n-> {args.out_reliability}")


if __name__ == "__main__":
    main()
