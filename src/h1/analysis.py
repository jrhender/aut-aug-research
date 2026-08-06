"""Inter-rater agreement for the blind phase."""

import sqlite3
from collections import Counter, defaultdict

from h1.export import latest_judgments
from h1.labels import NONE, bucket


def cohens_kappa(a: list[str], b: list[str]) -> float:
    """Cohen's kappa for two raters over the same items."""
    if len(a) != len(b):
        raise ValueError("rater sequences must be the same length")
    if not a:
        raise ValueError("no items to compare")
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    count_a, count_b = Counter(a), Counter(b)
    expected = sum(
        (count_a[k] / n) * (count_b[k] / n) for k in set(count_a) | set(count_b)
    )
    if expected == 1.0:
        return 1.0
    return (observed - expected) / (1 - expected)


def agreement_report(
    conn: sqlite3.Connection, rater_a: str, rater_b: str, phase: str = "blind"
) -> dict:
    """Agreement statistics over the samples both raters labelled."""
    by_rater: dict[str, dict[str, dict]] = defaultdict(dict)
    for row in latest_judgments(conn):
        if row["phase"] == phase and row["label"]:
            by_rater[row["rater_id"]][row["sample_id"]] = row

    a_rows, b_rows = by_rater[rater_a], by_rater[rater_b]
    shared = sorted(set(a_rows) & set(b_rows))
    if not shared:
        raise ValueError("the two raters share no labelled samples")

    a = [a_rows[s]["label"] for s in shared]
    b = [b_rows[s]["label"] for s in shared]

    within = cross = 0
    for x, y in zip(a, b):
        if x == y:
            continue
        if bucket(x) == bucket(y):
            within += 1
        else:
            cross += 1

    # Keyed on rater A's confidence: the question is whether a rater's own
    # hedging predicts disagreement, so one rater's scale has to be the axis.
    by_conf_hits: Counter = Counter()
    by_conf_total: Counter = Counter()
    for s, x, y in zip(shared, a, b):
        conf = a_rows[s]["confidence"]
        by_conf_total[conf] += 1
        by_conf_hits[conf] += x == y

    return {
        "n": len(shared),
        "raw_agreement": sum(x == y for x, y in zip(a, b)) / len(shared),
        "cohens_kappa": cohens_kappa(a, b),
        "binary_agreement": sum(bucket(x) == bucket(y) for x, y in zip(a, b))
        / len(shared),
        "within_bucket_disagreements": within,
        "cross_bucket_disagreements": cross,
        "none_rate": {
            rater_a: sum(x == NONE for x in a) / len(shared),
            rater_b: sum(y == NONE for y in b) / len(shared),
        },
        "agreement_by_confidence": {
            c: by_conf_hits[c] / by_conf_total[c] for c in by_conf_total
        },
    }
