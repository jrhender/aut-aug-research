"""Emit the headline rank-correlation table as CSV.

Three comparisons on one axis -- AEI against itself a month earlier, AEI
against its own first-party API, and AEI against our WildChat measurement --
so the WildChat figure can be read against a ceiling and a known-large
population shift rather than against zero alone.

Each is reported twice: on the comparison's own full task overlap, and on the
491 tasks the WildChat draw covers. The second is what makes the three
comparable, since a correlation measured over 2,274 tasks and one measured
over 491 are otherwise not the same quantity.
"""

import argparse
import csv
import json
from pathlib import Path

from h2.stats import bootstrap_ci, spearman

METRIC = "collaboration_bucket_augmentation_pct"


def aei_shares(csv_path: str, period: str) -> dict[str, float]:
    """The published augmentation share per O*NET task, on one period."""
    shares: dict[str, float] = {}
    with Path(csv_path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if (
                row["category_name"] == "onet"
                and row["hierarchy_level"] == "0"
                and row["geo_level"] == "global"
                and row["date_start"] == period
                and row["metric_id"] == METRIC
            ):
                shares[row["node_external_id"]] = float(row["value"])
    return shares


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--claude-csv", default="aei_claude_ai_2026-06-26.csv")
    ap.add_argument("--api-csv", default="aei_1p_api_2026-06-26.csv")
    ap.add_argument("--results", default="out/h2_results.json")
    ap.add_argument("--out", default="out/rank_correlations.csv")
    ap.add_argument("--out-h2-tasks", default="out/rank_correlations_h2_tasks.csv")
    args = ap.parse_args()

    claude_may = aei_shares(args.claude_csv, "2026-05-01")
    claude_apr = aei_shares(args.claude_csv, "2026-04-01")
    api_may = aei_shares(args.api_csv, "2026-05-01")

    results = json.loads(Path(args.results).read_text())
    ours = {task: rec["share"] for task, rec in results["per_task"].items()}

    comparisons = [
        ("AEI claude_ai across time", "claude_ai 2026-05", "claude_ai 2026-04", claude_may, claude_apr),
        ("AEI claude_ai vs first-party API", "claude_ai 2026-05", "1p_api 2026-05", claude_may, api_may),
        ("AEI claude_ai vs WildChat", "claude_ai 2026-05", f"WildChat k={results['quota']}", claude_may, ours),
    ]

    def table(restrict: set[str] | None) -> list[dict]:
        rows = []
        for label, source_a, source_b, a, b in comparisons:
            keys = set(a) & set(b)
            if restrict is not None:
                keys &= restrict
            pairs = [(a[k], b[k]) for k in sorted(keys)]
            lo, hi, _ = bootstrap_ci(pairs)
            rows.append(
                {
                    "comparison": label,
                    "source_a": source_a,
                    "source_b": source_b,
                    "n_tasks": len(pairs),
                    "spearman_rho": round(spearman(pairs), 4),
                    "ci95_low": round(lo, 4),
                    "ci95_high": round(hi, 4),
                }
            )
        return rows

    # `n_tasks` is not 491 on the restricted table's first two rows, and that is
    # not a bug: AEI publishes only 427 of the drawn tasks in the April release
    # and 362 in the first-party API, so "the same 491 tasks" is an upper bound
    # on each comparison rather than a count each one reaches.
    outputs = [
        (Path(args.out), "full overlap", table(None)),
        (Path(args.out_h2_tasks), "H2's 491 drawn tasks", table(set(ours))),
    ]

    for path, caption, rows in outputs:
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(f"{caption} -> {path}")
        for row in rows:
            print(
                f"  {row['comparison']:<34} n={row['n_tasks']:<5} "
                f"rho={row['spearman_rho']:+.3f} "
                f"[{row['ci95_low']:+.3f}, {row['ci95_high']:+.3f}]"
            )


if __name__ == "__main__":
    main()
