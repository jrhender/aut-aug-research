"""AEI's published per-task augmentation shares -- H2's comparator.

Every filter here is a pre-registration decision, fixed before any label
exists. AEI's task split has moved between releases, so the release itself is
pinned too: reading a later CSV silently changes what H2 was tested against.

`AEI_CSV` (source claude_ai) is the pre-registered primary comparator and the
default everywhere in this module. Passing a different CSV -- `1p_api`, say,
whose automation share is ceiling-compressed (71% of tasks in the 90-100 band,
12% tied at exactly 100.00) and whose month-to-month rank stability is
correspondingly weaker (rho ~0.81 against claude_ai's ~0.91) -- is a deliberate,
reportable act: nothing in this module hides that a swap happened, and
`source_note` always names the file actually read rather than the default.
"""

import csv
from pathlib import Path

AEI_CSV = "aei_claude_ai_2026-06-26.csv"
PERIOD = "2026-05-01"
METRIC = "collaboration_bucket_augmentation_pct"
GEO_LEVEL = "global"
CATEGORY = "onet"
TASK_LEVEL = "0"


def source_note(csv_path=AEI_CSV) -> str:
    """Describe the comparator actually used, naming the real file read.

    A constant here would lie the moment `--aei-csv` points somewhere else --
    there is no "source" column in AEI's CSV to check it against, so the note
    is built from the path actually passed rather than asserting a source
    (`claude_ai` versus `1p_api`) that the caller may have overridden.
    """
    return (
        f"AEI release {Path(csv_path).name}, period {PERIOD}, "
        f"{GEO_LEVEL} geography, hierarchy_level {TASK_LEVEL} (O*NET Task), "
        f"metric {METRIC}"
    )


def augmentation_shares(csv_path=AEI_CSV) -> dict[str, float]:
    """task_id -> published augmentation share, on the pre-registered slice."""
    shares: dict[str, float] = {}
    with Path(csv_path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if (
                row["category_name"] == CATEGORY
                and row["hierarchy_level"] == TASK_LEVEL
                and row["geo_level"] == GEO_LEVEL
                and row["date_start"] == PERIOD
                and row["metric_id"] == METRIC
            ):
                shares[row["node_external_id"]] = float(row["value"])
    return shares


def published_tasks(csv_path=AEI_CSV) -> set[str]:
    """The tasks AEI publishes a comparable share for."""
    return set(augmentation_shares(csv_path))
