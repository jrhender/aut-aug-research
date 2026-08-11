"""Parse-failure reporting.

The rate is a power constraint, not just a diagnostic: every parse failure is
a row the importer skips, so it leaves the reveal phase's denominator. At 296
samples the 5% default permits about 15 losses against a 95% interval of
roughly +/-3.4pp.

A rate that passes the threshold but concentrates in one region is worse than
its size suggests. The long multi-turn tail is where Task Iteration and
Feedback Loop concentrate, so length-correlated failures preferentially delete
the augmentation-side labels. Hence the breakdowns.
"""

from h1.classifier.parse import PARSE_ERROR

DEFAULT_THRESHOLD = 0.05

_TURN_BUCKETS = ((1, 1), (2, 3), (4, 10), (11, None))


def _turn_bucket(n_turns) -> str:
    n_turns = int(n_turns)
    if n_turns < 1:
        raise ValueError(f"n_turns must be at least 1, got {n_turns}")
    for low, high in _TURN_BUCKETS:
        if high is None:
            return f"{low}+"
        if low <= n_turns <= high:
            return str(low) if low == high else f"{low}-{high}"
    raise AssertionError("unreachable: the last bucket is open-ended")


def _gwa_label(gwa) -> str:
    """Display form of a GWA group key.

    Spelled out rather than `str(gwa)`, which would render the null group as
    "None" -- indistinguishable at a glance from the `None` label, which is a
    substantive AEI classification and the one value in this vocabulary that
    must never be confused with an absence.
    """
    return "(no GWA)" if gwa is None else str(gwa)


def _tally(records, key) -> dict:
    groups: dict[str, dict] = {}
    for record in records:
        cell = groups.setdefault(key(record), {"n": 0, "n_parse_error": 0})
        cell["n"] += 1
        if record["label"] == PARSE_ERROR:
            cell["n_parse_error"] += 1
    for cell in groups.values():
        cell["rate"] = cell["n_parse_error"] / cell["n"]
    return groups


def parse_error_report(records: list[dict], threshold: float = DEFAULT_THRESHOLD) -> dict:
    """Rate overall, by turn-count bucket, and by GWA."""
    total = len(records)
    failures = sum(1 for record in records if record["label"] == PARSE_ERROR)
    rate = failures / total if total else 0.0
    return {
        "n": total,
        "n_parse_error": failures,
        "rate": rate,
        "threshold": threshold,
        "over_threshold": rate > threshold,
        "by_turn_bucket": _tally(records, lambda r: _turn_bucket(r["n_turns"])),
        "by_gwa": _tally(records, lambda r: r["gwa_id"]),
    }


def format_report(report: dict) -> str:
    """Human-readable summary for the CLI."""
    lines = [
        f"parse_error: {report['n_parse_error']}/{report['n']} "
        f"({report['rate']:.1%}, threshold {report['threshold']:.1%})"
    ]
    lines.append("  by turn count:")
    for bucket, cell in sorted(report["by_turn_bucket"].items()):
        lines.append(
            f"    {bucket:>6}  {cell['n_parse_error']:>3}/{cell['n']:<4} {cell['rate']:.1%}"
        )
    # A draw that is not stratified by GWA leaves gwa_id null -- H2's draw is
    # stratified by task and carries no GWA at all. `sample_metadata` fills
    # missing fields with None rather than raising, so those runs arrive here
    # with a single None-keyed group. Both the sort key and the width spec have
    # to survive that: this report prints *before* write_labels, so a TypeError
    # here discards a completed run's labels entirely, which at H2's scale is an
    # hour and ~$9 lost to a formatting call, with no resume.
    worst = sorted(
        report["by_gwa"].items(), key=lambda kv: (-kv[1]["rate"], _gwa_label(kv[0]))
    )[:5]
    lines.append("  worst GWAs:")
    for gwa, cell in worst:
        lines.append(
            f"    {_gwa_label(gwa):>12}  {cell['n_parse_error']:>3}/"
            f"{cell['n']:<4} {cell['rate']:.1%}"
        )
    return "\n".join(lines)
