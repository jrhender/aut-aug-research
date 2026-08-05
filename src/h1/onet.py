"""O*NET crosswalk: task statements to Generalized Work Activities."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import pandas as pd


def gwa_id_from_dwa(dwa_id: str) -> str:
    """Return the GWA element ID containing a DWA element ID.

    O*NET element IDs are hierarchical: the GWA is the five-component
    prefix of its DWA. Raises ValueError on anything not shaped like a DWA.
    """
    parts = dwa_id.split(".")
    if len(parts) != 7:
        raise ValueError(f"not a DWA element ID: {dwa_id!r}")
    if not parts[5].startswith("I") or not parts[6].startswith("D"):
        raise ValueError(f"not a DWA element ID: {dwa_id!r}")
    return ".".join(parts[:5])


@dataclass(frozen=True)
class Crosswalk:
    task_to_gwa: dict[str, str]
    gwa_names: dict[str, str]
    task_statements: dict[str, str]


def load_crosswalk(onet_dir: Path) -> Crosswalk:
    """Build task-ID to GWA lookups from the O*NET text release.

    A task mapping to several GWAs is assigned its most frequent one, ties
    broken by lowest GWA ID. Tasks with no DWA rows are omitted rather than
    guessed at; callers report the resulting unmappable rate.
    """
    onet_dir = Path(onet_dir)
    statements = pd.read_csv(
        onet_dir / "Task Statements.txt", sep="\t", dtype=str, encoding="utf-8"
    )
    dwas = pd.read_csv(
        onet_dir / "Tasks to DWAs.txt", sep="\t", dtype=str, encoding="utf-8"
    )
    content = pd.read_csv(
        onet_dir / "Content Model Reference.txt", sep="\t", dtype=str, encoding="utf-8"
    )

    per_task: dict[str, list[str]] = defaultdict(list)
    for task_id, dwa_id in zip(dwas["Task ID"], dwas["DWA ID"]):
        per_task[task_id].append(gwa_id_from_dwa(dwa_id))

    task_to_gwa: dict[str, str] = {}
    for task_id, gwa_ids in per_task.items():
        counts = Counter(gwa_ids)
        best = max(counts.values())
        task_to_gwa[task_id] = min(g for g, n in counts.items() if n == best)

    gwa_names = dict(zip(content["Element ID"], content["Element Name"]))
    task_statements = dict(zip(statements["Task ID"], statements["Task"]))
    return Crosswalk(task_to_gwa, gwa_names, task_statements)
