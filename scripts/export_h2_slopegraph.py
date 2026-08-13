"""Emit the per-task chart data for the ours-vs-AEI slopegraph.

Joins three sources the analysis never needed together: `h2_results.json`'s
per-task shares, O*NET task statements (for labels a reader can recognise), and
the DWA crosswalk (for the Generalized Work Activity each task rolls up to).

The GWA grouping is `h1.onet`'s rule reimplemented on the raw text release
rather than imported: `h1.onet.load_crosswalk` pulls in pandas, which this
worktree's interpreter cannot load, and the rule -- most frequent GWA, ties to
the lowest ID -- is four lines. Deliberate duplication, noted here so a reader
does not take it for an accidental second implementation.
"""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path


def gwa_of_dwa(dwa_id: str) -> str:
    """The GWA element ID containing a DWA element ID: its five-part prefix."""
    return ".".join(dwa_id.split(".")[:5])


def load_onet(onet_dir: Path) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    statements: dict[str, str] = {}
    with (onet_dir / "Task Statements.txt").open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            statements.setdefault(row["Task ID"], row["Task"])

    per_task: dict[str, list[str]] = defaultdict(list)
    with (onet_dir / "Tasks to DWAs.txt").open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            per_task[row["Task ID"]].append(gwa_of_dwa(row["DWA ID"]))
    task_to_gwa = {
        task: min(Counter(gwas).most_common(), key=lambda kv: (-kv[1], kv[0]))[0]
        for task, gwas in per_task.items()
    }

    names: dict[str, str] = {}
    with (onet_dir / "Content Model Reference.txt").open(
        encoding="utf-8", newline=""
    ) as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            names[row["Element ID"]] = row["Element Name"]

    return statements, task_to_gwa, names


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="out/h2_results.json")
    ap.add_argument("--onet-dir", required=True)
    ap.add_argument("--out", default="out/h2_slopegraph.json")
    args = ap.parse_args()

    results = json.loads(Path(args.results).read_text())
    statements, task_to_gwa, gwa_names = load_onet(Path(args.onet_dir))

    tasks = []
    for task_id, rec in results["per_task"].items():
        gwa = task_to_gwa.get(task_id)
        tasks.append(
            {
                "id": task_id,
                "statement": statements.get(task_id, f"(task {task_id})"),
                "ours": round(rec["share"], 2),
                "aei": round(rec["aei_share"], 2),
                "n": rec["n_bucketed"],
                # Tasks with no DWA rows keep a null group rather than a guessed
                # one; the chart counts them so the omission stays visible.
                "gwa": gwa,
                "gwa_name": gwa_names.get(gwa) if gwa else None,
            }
        )
    tasks.sort(key=lambda t: t["ours"])

    groups: dict[str, list[dict]] = defaultdict(list)
    for task in tasks:
        if task["gwa"]:
            groups[task["gwa"]].append(task)

    payload = {
        "meta": {
            "quota": results["quota"],
            "n_tasks": results["n_tasks"],
            "rho": results["rho"],
            "ci95": results["ci95"],
            "rho_corrected": results["rho_corrected"],
            "reliability": results["ceiling"].get("reliability"),
            "comparator": results["comparator"],
            "n_ungrouped": sum(1 for t in tasks if not t["gwa"]),
        },
        "tasks": tasks,
        "groups": sorted(
            (
                {
                    "gwa": gwa,
                    "name": gwa_names.get(gwa, gwa),
                    "n_tasks": len(members),
                    "ours": round(sum(t["ours"] for t in members) / len(members), 2),
                    "aei": round(sum(t["aei"] for t in members) / len(members), 2),
                }
                for gwa, members in groups.items()
            ),
            key=lambda g: g["ours"],
        ),
    }

    Path(args.out).write_text(json.dumps(payload, indent=1))
    print(f"{len(tasks)} tasks, {len(payload['groups'])} GWA groups -> {args.out}")
    print(f"ungrouped (no DWA rows): {payload['meta']['n_ungrouped']}")


if __name__ == "__main__":
    main()
