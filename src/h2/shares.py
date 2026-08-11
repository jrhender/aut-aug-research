"""Per-task augmentation share, built to match AEI's construction exactly.

Verified against all 2,691 published tasks: AEI's six pattern percentages sum
to 100 (max deviation 0.020), its two buckets sum to 100 (max deviation 0.010),
and (directive + feedback_loop) renormalised over the non-`None` conversations
reproduces the published automation share with a mean residual of 0.000 and a
maximum absolute residual of 0.077.

So `None` leaves the denominator and stays in the data. Dropping it at import
would restrict the measure to the classifier's confident cases; leaving it in
the denominator would compare a six-way share against AEI's five-way one.
`h1.labels.bucket` already encodes the mapping and is reused rather than
restated -- two copies of the automation/augmentation split would be two things
to keep in agreement with the comparator.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from h1.classifier.parse import PARSE_ERROR
from h1.labels import NONE, bucket


@dataclass(frozen=True)
class TaskShare:
    """One task's share, with every excluded count kept beside it.

    The counts are not diagnostics. `share` is computed on `n_bucketed` alone,
    so a task whose denominator was thinned by `None` or `parse_error` carries
    a noisier estimate than its quota suggests, and the analysis needs to see
    that rather than infer it.
    """

    task_id: str
    share: float | None
    n_bucketed: int
    n_none: int
    n_parse_error: int
    n_total: int


def load_labels(path) -> tuple[dict, dict[str, str]]:
    """A classifier label file to (header, {sample_id: label})."""
    lines = [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not lines:
        raise ValueError(f"{path} is empty")
    header, records = lines[0], lines[1:]
    if header.get("record_type") != "header":
        raise ValueError(f"{path}: first line is not a header record")
    return header, {r["sample_id"]: r["label"] for r in records}


def task_shares(
    labels: dict[str, str], draw_records: list[dict], quota: int | None = None
) -> dict[str, TaskShare]:
    """Augmentation share per task, optionally read down to the first `quota`.

    `quota` truncates by `task_rank`, not by list position, so the result does
    not depend on how the caller ordered the records -- a draw read back from
    disk, sliced, or filtered still means the same thing.

    A sample with no label is counted in `n_total` and nowhere else. That is
    the honest reading: the run did not reach it, so it is neither a
    classification nor a failure to classify.
    """
    by_task: dict[str, list[dict]] = {}
    for record in draw_records:
        if quota is not None and record["task_rank"] >= quota:
            continue
        by_task.setdefault(record["primary_task_id"], []).append(record)

    out: dict[str, TaskShare] = {}
    for task_id, records in by_task.items():
        aug = auto = n_none = n_err = 0
        for record in records:
            label = labels.get(record["sample_id"])
            if label is None:
                continue
            if label == PARSE_ERROR:
                n_err += 1
                continue
            if label == NONE:
                n_none += 1
                continue
            if bucket(label) == "augmentation":
                aug += 1
            else:
                auto += 1
        n_bucketed = aug + auto
        out[task_id] = TaskShare(
            task_id=task_id,
            share=(100.0 * aug / n_bucketed) if n_bucketed else None,
            n_bucketed=n_bucketed,
            n_none=n_none,
            n_parse_error=n_err,
            n_total=len(records),
        )
    return out
