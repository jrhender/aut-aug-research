"""AEI's published per-task augmentation shares -- H2's comparator.

Every filter here is a pre-registration decision, fixed before any label
exists. AEI's task split has moved between releases, so the release itself is
pinned too: reading a later CSV silently changes what H2 was tested against.

`1p_api` is deliberately unreachable from this module. Its automation share is
ceiling-compressed (71% of tasks in the 90-100 band, 12% tied at exactly
100.00) and its month-to-month rank stability is correspondingly weaker
(rho ~0.81 against claude_ai's ~0.91), so it is a secondary comparison to be
run explicitly and caveated, never a default.
"""

import csv
from pathlib import Path

AEI_CSV = "aei_claude_ai_2026-06-26.csv"
PERIOD = "2026-05-01"
METRIC = "collaboration_bucket_augmentation_pct"
GEO_LEVEL = "global"
CATEGORY = "onet"
TASK_LEVEL = "0"

SOURCE_NOTE = (
    f"AEI sixth release {AEI_CSV}, source claude_ai, period {PERIOD}, "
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
