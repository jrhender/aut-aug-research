"""Split the ours-vs-AEI agreement into its between- and within-activity parts.

Exploratory, and post-hoc: this was run after the work-activity figure looked
more correlated than the pre-registered task-level rho of 0.065, not before.
It is not part of H2's pre-registration and should not be reported as though
it were.

The task-level statistic asks whether the two sources order individual O*NET
tasks alike. That question decomposes: they may agree about which *families*
of work skew augmentative (between) while disagreeing about which task within
a family does (within). Reporting only the pooled figure hides which of the
two is null.

`min_group_size` sweeps a threshold rather than fixing one, because the
between-group estimate is sensitive to it and a single chosen threshold would
be a forking path. The sweep is the honest presentation: it shows the
sensitivity instead of picking a winner.

Emits:
  out/group_decomposition.csv   one row per threshold
  out/work_activity_means.csv   the 29 group means behind figure 3
"""

import argparse
import csv
import json
import random
import statistics as st
from pathlib import Path

from h2.stats import bootstrap_ci, spearman

THRESHOLDS = (1, 2, 3, 5, 10, 20)
PERMUTATIONS = 5000
SEED = 20260813


def group_means(by_gwa: dict, keep: set, aei_of) -> list[tuple[float, float]]:
    return [
        (
            st.mean(t["ours"] for t in by_gwa[g]),
            st.mean(aei_of(t) for t in by_gwa[g]),
        )
        for g in sorted(keep)
    ]


def permutation_p(by_gwa: dict, keep: set, tasks: list, observed: float) -> tuple[float, float]:
    """Two-sided p for the between-group rho, and the null's sd.

    The null shuffles AEI across tasks -- no task-level relationship at all --
    while holding every group's size exactly as observed. That control matters:
    with nine single-task groups, the between-group statistic has a wide null
    on its own, and without holding sizes fixed a positive result could simply
    be reporting the group-size structure back at itself.
    """
    aei_values = [t["aei"] for t in tasks]
    rng = random.Random(SEED)
    null = []
    for _ in range(PERMUTATIONS):
        shuffled = aei_values[:]
        rng.shuffle(shuffled)
        lookup = {t["id"]: v for t, v in zip(tasks, shuffled)}
        null.append(spearman(group_means(by_gwa, keep, lambda t: lookup[t["id"]])))
    hits = sum(1 for v in null if abs(v) >= abs(observed))
    return hits / len(null), st.pstdev(null)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="out/h2_slopegraph.json")
    ap.add_argument("--out", default="out/group_decomposition.csv")
    ap.add_argument("--out-group-means", default="out/work_activity_means.csv")
    args = ap.parse_args()

    payload = json.loads(Path(args.data).read_text())
    tasks, groups = payload["tasks"], payload["groups"]

    by_gwa: dict[str, list[dict]] = {}
    for task in tasks:
        by_gwa.setdefault(task["gwa"], []).append(task)

    rows = []
    for threshold in THRESHOLDS:
        keep = {g for g, members in by_gwa.items() if len(members) >= threshold}
        between = group_means(by_gwa, keep, lambda t: t["aei"])
        b_rho = spearman(between)
        b_lo, b_hi, _ = bootstrap_ci(between)
        p, null_sd = permutation_p(by_gwa, keep, tasks, b_rho)

        # Single-task groups are dropped from the within-group side: centring a
        # group of one yields the point (0, 0), which is not a measurement of
        # anything and would pile up at the origin.
        within = []
        for gwa in sorted(keep):
            members = by_gwa[gwa]
            if len(members) < 2:
                continue
            mo = st.mean(t["ours"] for t in members)
            ma = st.mean(t["aei"] for t in members)
            within += [(t["ours"] - mo, t["aei"] - ma) for t in members]
        w_rho = spearman(within)
        w_lo, w_hi, _ = bootstrap_ci(within)

        rows.append(
            {
                "min_group_size": threshold,
                "n_groups": len(keep),
                "between_rho": round(b_rho, 4),
                "between_ci95_low": round(b_lo, 4),
                "between_ci95_high": round(b_hi, 4),
                "between_perm_p": round(p, 4),
                "between_perm_null_sd": round(null_sd, 4),
                "n_tasks_within": len(within),
                "within_rho": round(w_rho, 4),
                "within_ci95_low": round(w_lo, 4),
                "within_ci95_high": round(w_hi, 4),
                # Range restriction, which is why the between estimate falls
                # away at the strict thresholds: the surviving groups are the
                # broad catch-all activities, whose means sit in a narrow band.
                "sd_group_mean_ours": round(st.pstdev([p_[0] for p_ in between]), 3),
                "sd_group_mean_aei": round(st.pstdev([p_[1] for p_ in between]), 3),
            }
        )

    out = Path(args.out)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    means_out = Path(args.out_group_means)
    with means_out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["gwa_id", "work_activity", "n_tasks", "wildchat_pct", "aei_pct", "gap_pp"],
        )
        writer.writeheader()
        for g in sorted(groups, key=lambda g: -g["ours"]):
            writer.writerow(
                {
                    "gwa_id": g["gwa"],
                    "work_activity": g["name"],
                    "n_tasks": g["n_tasks"],
                    "wildchat_pct": g["ours"],
                    "aei_pct": g["aei"],
                    "gap_pp": round(g["aei"] - g["ours"], 2),
                }
            )

    header = f"{'min_size':>9}{'groups':>8}{'between':>10}{'perm_p':>9}{'tasks':>8}{'within':>9}"
    print(header)
    for row in rows:
        print(
            f"{row['min_group_size']:>9}{row['n_groups']:>8}{row['between_rho']:>+10.3f}"
            f"{row['between_perm_p']:>9.3f}{row['n_tasks_within']:>8}{row['within_rho']:>+9.3f}"
        )
    print(f"\n-> {out}\n-> {means_out}")


if __name__ == "__main__":
    main()
