"""Write a run's classifier labels.

`sample_id`, `run_id` and `label` are exactly the columns of the harness's
`classifier_labels` table (src/h1/db.py), so the importer is a straight load.
`model_id` and `prompt_version` are run-level facts, carried redundantly on
each record so a single line is self-describing; the importer checks them
against the header and refuses a file where they disagree. `thinking` and
`raw_completion` are additive and ignored by it.

One file per run, never appended to: the header is the `classifier_runs` row,
and a file spanning two models could not have one. See classifier spec section
6.3 for the naming convention across judge models.

Writing a file rather than the database keeps the run repeatable and
inspectable without touching a database that holds live judgments.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

# The `classifier_labels` columns.
TABLE_COLUMNS = ("sample_id", "run_id", "label")

# What every record must carry: the table columns plus the run-level fields the
# importer cross-checks against the header.
RECORD_COLUMNS = (*TABLE_COLUMNS, "model_id", "prompt_version")


def run_header(
    *,
    model_id: str,
    model_params: dict,
    prompt_version: str,
    renderer_version: str,
    run_id: str,
    draw_sha256: str,
    inspect_version: str,
    h1_version: str,
) -> dict:
    """Provenance for the run. `draw_sha256` is the load-bearing field."""
    return {
        "model_id": model_id,
        "model_params": model_params,
        "prompt_version": prompt_version,
        "renderer_version": renderer_version,
        "run_id": run_id,
        "draw_sha256": draw_sha256,
        "inspect_version": inspect_version,
        "h1_version": h1_version,
        "written_at": datetime.now(UTC).isoformat(),
    }


def write_labels(path, header: dict, records: list[dict]) -> None:
    """Write the header and one line per label. Never overwrites."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(
            f"{path} already exists. A label set is evidence: write to a new path "
            "rather than replacing one."
        )
    for record in records:
        missing = [column for column in RECORD_COLUMNS if column not in record]
        if missing:
            raise ValueError(
                f"record {record.get('sample_id')!r} is missing columns: {missing}"
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps({"record_type": "header", **header}) + "\n")
        for record in records:
            handle.write(json.dumps({"record_type": "label", **record}) + "\n")
