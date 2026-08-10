"""Agreement between label sources — raters and classifier runs alike."""

import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass

from h1.export import latest_judgments
from h1.labels import NONE, PATTERNS, bucket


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
    """Agreement statistics over the samples both raters labelled.

    Spec §6.2 asks for two different denominators, and mixing them up
    inflates a published number by double digits:

    - ``n``, ``raw_agreement``, ``cohens_kappa`` and ``none_rate`` are
      **6-way** measures over every shared labelled sample, `None`
      included. §6.2 wants them that way — `None` is a permitted answer
      of the instrument, so agreeing on it is real agreement.
    - ``binary_agreement``, ``within_bucket_disagreements`` and
      ``cross_bucket_disagreements`` are computed over the
      **five-pattern subset only** (``n_binary``): items where *both*
      raters returned one of the five patterns. §6.2 defines the binary
      over the five patterns and requires `None` to be "reported
      separately", which is what ``none_none`` and ``none_vs_pattern``
      are for. Folding `None` in as a third bucket would let None-None
      pairs count as agreement on the automation/augmentation binary and
      would turn None-calibration divergence into "cross-bucket"
      disagreement — the one number §6.2 means to be a genuine
      automation-versus-augmentation failure.

    Blind-phase only. Phase 2 records `adequacy` and no label, so this
    function's label filter would find nothing there and report "no shared
    labelled samples" — true, and a misleading way to say "you want a
    different function". Use `adequacy_report`.
    """
    if phase != "blind":
        raise ValueError(
            f"agreement_report compares labels and the {phase!r} phase records "
            "none. Phase 2 records adequacy; use adequacy_report."
        )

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

    # The binary is defined over the five patterns; `None` is reported
    # separately (see docstring, spec §6.2).
    within = cross = bucket_hits = n_binary = 0
    none_none = none_vs_pattern = 0
    for x, y in zip(a, b):
        if x == NONE and y == NONE:
            none_none += 1
            continue
        if x == NONE or y == NONE:
            none_vs_pattern += 1
            continue
        n_binary += 1
        if bucket(x) == bucket(y):
            bucket_hits += 1
            if x != y:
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
        # None when no shared item has a pattern from both raters: there is
        # no five-pattern subset to average over, and 0.0 would read as
        # total disagreement rather than "not measurable".
        "n_binary": n_binary,
        "binary_agreement": (bucket_hits / n_binary) if n_binary else None,
        "within_bucket_disagreements": within,
        "cross_bucket_disagreements": cross,
        "none_none": none_none,
        "none_vs_pattern": none_vs_pattern,
        "none_rate": {
            rater_a: sum(x == NONE for x in a) / len(shared),
            rater_b: sum(y == NONE for y in b) / len(shared),
        },
        "agreement_by_confidence": {
            c: by_conf_hits[c] / by_conf_total[c] for c in by_conf_total
        },
    }


# --- label sources ----------------------------------------------------------
#
# Classifier spec §8.3: with a run dimension in the schema, the natural
# generalization of "compare two raters" is "compare two *label sources*",
# where a source is a rater in a phase or a classifier run. Rater-vs-rater,
# judge-vs-rater (spec §6.3) and judge-vs-judge are then one function with
# different arguments, which is the alternative to the export component growing
# three near-identical reports that drift apart.


@dataclass(frozen=True)
class Source:
    """A set of labels over the draw: one rater's, or one run's."""

    kind: str  # "rater" or "judge"
    id: str
    phase: str = "blind"  # raters only

    def __str__(self) -> str:
        return f"{self.id} ({self.phase})" if self.kind == "rater" else self.id


def rater(rater_id: str, phase: str = "blind") -> Source:
    return Source("rater", rater_id, phase)


def judge(run_id: str) -> Source:
    return Source("judge", run_id)


def _load(conn: sqlite3.Connection, source: Source) -> tuple[dict, dict]:
    """This source's labels by sample_id, and its confidences where it has any."""
    if source.kind == "rater":
        rows = {
            row["sample_id"]: row
            for row in latest_judgments(conn)
            if row["rater_id"] == source.id
            and row["phase"] == source.phase
            and row["label"]
        }
        if not rows:
            raise ValueError(
                f"rater {source.id!r} has no labelled judgments in the "
                f"{source.phase!r} phase"
                + (
                    " — phase 2 records adequacy and no label, so it has no "
                    "labels to compare; use adequacy_report"
                    if source.phase == "reveal"
                    else ""
                )
            )
        return (
            {sid: row["label"] for sid, row in rows.items()},
            {sid: row["confidence"] for sid, row in rows.items()},
        )

    if source.kind != "judge":
        raise ValueError(f"unknown source kind: {source.kind!r}")

    labels = dict(
        conn.execute(
            "SELECT sample_id, label FROM classifier_labels WHERE run_id = ?",
            (source.id,),
        )
    )
    if not labels:
        raise ValueError(
            f"no labels for run {source.id!r}; import them before comparing"
        )
    return labels, {}


def _provenance(conn: sqlite3.Connection, source: Source) -> dict:
    if source.kind == "rater":
        return {"kind": "rater", "id": source.id, "phase": source.phase}
    row = conn.execute(
        "SELECT model_id, prompt_version, renderer_version, draw_sha256"
        " FROM classifier_runs WHERE run_id = ?",
        (source.id,),
    ).fetchone()
    return {"kind": "judge", "id": source.id, **dict(row)}


def _comparability(conn: sqlite3.Connection, a: dict, b: dict) -> list[str]:
    """Classifier spec §8.6 — say so rather than proceeding quietly.

    Two runs are a model comparison only if everything except the model was
    held fixed. Nothing fails when it was not; the number is simply
    attributable to the wrong cause, which is why this is reported rather than
    raised.
    """
    warnings = []
    judges = [p for p in (a, b) if p["kind"] == "judge"]
    if len(judges) == 2:
        for field in ("prompt_version", "renderer_version", "draw_sha256"):
            if judges[0][field] != judges[1][field]:
                warnings.append(
                    f"the two runs differ on {field} "
                    f"({judges[0][field]!r} vs {judges[1][field]!r}), so a "
                    "difference between them is not a model effect"
                )
    store_draw = conn.execute(
        "SELECT value FROM run_config WHERE key = 'sample_sha256'"
    ).fetchone()
    for provenance in judges:
        if store_draw and provenance["draw_sha256"] != store_draw[0]:
            warnings.append(
                f"run {provenance['id']} was made against a different draw "
                f"than this store holds"
            )
    return warnings


def _turn_bucket(n_turns: int) -> str:
    if n_turns <= 1:
        return "1"
    if n_turns <= 3:
        return "2-3"
    if n_turns <= 10:
        return "4-10"
    return "11+"


def concurring_samples(
    conn: sqlite3.Connection, rater_a: str, rater_b: str, phase: str = "blind"
) -> set[str]:
    """Samples two raters labelled identically — spec §6.3's sensitivity set.

    Unavailable while the study is single-rater; the caller gets the same
    "no labelled judgments" refusal `_load` gives, rather than an empty set
    that would silently restrict a comparison to nothing.
    """
    a_labels, _ = _load(conn, rater(rater_a, phase))
    b_labels, _ = _load(conn, rater(rater_b, phase))
    return {
        sid
        for sid in set(a_labels) & set(b_labels)
        if a_labels[sid] == b_labels[sid]
    }


def comparison_report(
    conn: sqlite3.Connection,
    source_a: Source,
    source_b: Source,
    *,
    only_samples: set[str] | None = None,
) -> dict:
    """Agreement between any two label sources, on both of spec §6.3's denominators.

    §6.3 requires two denominators and warns that reporting either alone
    misleads — the first flatters nothing but compares unlike things, the
    second flatters the classifier:

    - **Full sample** (``n_full``): every item both sources labelled, `None`
      included. The honest measure against an unfiltered corpus.
    - **AEI-faithful** (``n_five_pattern``): restricted to items where *both*
      sources returned one of the five patterns, which is closer to what
      Appendix C appears to have measured and therefore the number to set
      beside 90.7%. ``agreement_five_pattern`` is exact-label agreement over
      that subset; ``binary_agreement`` is the automation/augmentation
      collapse of the same subset, so the two share a denominator with each
      other but not with ``agreement_full``.

    The gap between the two is informative in itself: it is mostly `None`
    calibration, which ``none_concordance`` breaks out.

    ``only_samples`` restricts the comparison to a given set — spec §6.3's
    sensitivity over items where two raters concur, via `concurring_samples`.
    """
    a_labels, a_confidence = _load(conn, source_a)
    b_labels, b_confidence = _load(conn, source_b)

    # A judge has no confidence to condition on, so the axis follows whichever
    # source has one rather than the argument order. Keyed on the first that
    # does: the question is whether a rater's own hedging predicts
    # disagreement, so one scale has to be the axis, but which *position* the
    # rater was passed in is not a fact about the study.
    confidence = a_confidence or b_confidence
    confidence_axis = str(source_a) if a_confidence else (
        str(source_b) if b_confidence else None
    )

    shared = set(a_labels) & set(b_labels)
    excluded = 0
    if only_samples is not None:
        excluded = len(shared - only_samples)
        shared &= only_samples
    shared = sorted(shared)
    if not shared:
        raise ValueError(
            f"{source_a} and {source_b} share no labelled samples"
            + (" within only_samples" if only_samples is not None else "")
        )

    a = [a_labels[s] for s in shared]
    b = [b_labels[s] for s in shared]

    five = [(s, x, y) for s, x, y in zip(shared, a, b) if x in PATTERNS and y in PATTERNS]
    within = cross = bucket_hits = 0
    for _, x, y in five:
        if bucket(x) == bucket(y):
            bucket_hits += 1
            if x != y:
                within += 1
        else:
            cross += 1

    # `None` is a judgment the prompt solicits, not a missing answer, so its
    # calibration is reported rather than filtered (classifier spec §8.7).
    # `none_concordance` is over items *either* source called `None`: a rate
    # over all shared items would be dominated by the pairs where neither did.
    either_none = [(x, y) for x, y in zip(a, b) if NONE in (x, y)]
    both_none = sum(x == y == NONE for x, y in either_none)

    turns = dict(conn.execute("SELECT sample_id, n_turns FROM samples"))
    by_turns_hits: Counter = Counter()
    by_turns_total: Counter = Counter()
    for s, x, y in zip(shared, a, b):
        key = _turn_bucket(turns[s])
        by_turns_total[key] += 1
        by_turns_hits[key] += x == y

    by_conf_hits: Counter = Counter()
    by_conf_total: Counter = Counter()
    for s, x, y in zip(shared, a, b):
        if confidence.get(s):
            by_conf_total[confidence[s]] += 1
            by_conf_hits[confidence[s]] += x == y

    provenance_a = _provenance(conn, source_a)
    provenance_b = _provenance(conn, source_b)

    return {
        "source_a": provenance_a,
        "source_b": provenance_b,
        "comparability_warnings": _comparability(conn, provenance_a, provenance_b),
        # -- full sample, `None` included
        "n_full": len(shared),
        "agreement_full": sum(x == y for x, y in zip(a, b)) / len(shared),
        "cohens_kappa": cohens_kappa(a, b),
        # -- AEI-faithful: both sources returned one of the five patterns
        "n_five_pattern": len(five),
        "agreement_five_pattern": (
            sum(x == y for _, x, y in five) / len(five) if five else None
        ),
        "binary_agreement": (bucket_hits / len(five)) if five else None,
        "within_bucket_disagreements": within,
        "cross_bucket_disagreements": cross,
        # -- `None` calibration, reported not filtered
        "none_rate": {
            str(source_a): sum(x == NONE for x in a) / len(shared),
            str(source_b): sum(y == NONE for y in b) / len(shared),
        },
        "n_either_none": len(either_none),
        "none_concordance": (both_none / len(either_none)) if either_none else None,
        # -- where the disagreement is
        "confusion": {
            f"{x} -> {y}": count
            for (x, y), count in Counter(
                (x, y) for x, y in zip(a, b) if x != y
            ).most_common()
        },
        "agreement_by_turns": {
            key: by_turns_hits[key] / by_turns_total[key] for key in by_turns_total
        },
        "confidence_axis": confidence_axis,
        "agreement_by_confidence": {
            c: by_conf_hits[c] / by_conf_total[c] for c in by_conf_total
        },
        "n_excluded_by_restriction": excluded,
    }


def adequacy_report(
    conn: sqlite3.Connection, rater_id: str, run_id: str | None = None
) -> dict:
    """Phase 2: how often the revealed label was judged the best categorization.

    This is the figure that sits beside AEI's 90.7%, and spec §5.2's point is
    that it is *not* the blind agreement rate. Adequacy asks whether a label is
    defensible; blind agreement asks whether the rater would have chosen it
    unprompted. ``permissiveness_gap`` is the difference over the same items,
    which is how much of a published adequacy figure is attributable to the
    protocol rather than to the classifier.

    Two denominators again, for the reason §1 of the harness spec gives:
    Appendix C's validation names only the five patterns, so
    ``adequacy_rate_five_pattern`` excludes items the classifier called `None`
    while ``adequacy_rate`` keeps them. `None` items are revealed and asked
    about (classifier spec §8.7); the filter is applied here, at analysis time.
    """
    run_id = run_id or conn.execute(
        "SELECT value FROM run_config WHERE key = 'reveal_run_id'"
    ).fetchone()[0]

    classifier = dict(
        conn.execute(
            "SELECT sample_id, label FROM classifier_labels WHERE run_id = ?",
            (run_id,),
        )
    )
    rows = latest_judgments(conn)
    judged = {
        row["sample_id"]: row
        for row in rows
        if row["rater_id"] == rater_id
        and row["phase"] == "reveal"
        and row["adequacy"] is not None
    }
    if not judged:
        raise ValueError(f"rater {rater_id!r} has no phase-2 judgments")

    blind = {
        row["sample_id"]: row["label"]
        for row in rows
        if row["rater_id"] == rater_id and row["phase"] == "blind" and row["label"]
    }
    turns = dict(conn.execute("SELECT sample_id, n_turns FROM samples"))
    assigned = conn.execute(
        "SELECT count(*) FROM assignments WHERE rater_id = ? AND phase = 'reveal'",
        (rater_id,),
    ).fetchone()[0]

    items = sorted(judged)
    adequate = {s: bool(judged[s]["adequacy"]) for s in items}

    def rate(subset):
        subset = [s for s in subset if s in adequate]
        return (sum(adequate[s] for s in subset) / len(subset)) if subset else None

    five = [s for s in items if classifier.get(s) in PATTERNS]

    by_label: dict[str, dict] = {}
    for label in sorted({classifier[s] for s in items if s in classifier}):
        subset = [s for s in items if classifier.get(s) == label]
        by_label[label] = {"n": len(subset), "adequacy_rate": rate(subset)}

    by_turns: dict[str, dict] = {}
    for key in sorted({_turn_bucket(turns[s]) for s in items}):
        subset = [s for s in items if _turn_bucket(turns[s]) == key]
        by_turns[key] = {"n": len(subset), "adequacy_rate": rate(subset)}

    # The protocol comparison: items this rater also judged blind, split by
    # whether their blind label matched the label they were later shown.
    both = [s for s in items if s in blind and s in classifier]
    concordant = [s for s in both if blind[s] == classifier[s]]
    discordant = [s for s in both if blind[s] != classifier[s]]
    blind_agreement = (len(concordant) / len(both)) if both else None
    adequacy_over_both = rate(both)

    return {
        "rater_id": rater_id,
        "run_id": run_id,
        "draw_size": conn.execute("SELECT count(*) FROM samples").fetchone()[0],
        # The phase-2 denominator: the draw minus what the revealed run failed
        # to parse, since those samples are never assigned (spec §8's gate).
        "n_assigned": assigned,
        "n_judged": len(items),
        "adequacy_rate": rate(items),
        "n_five_pattern": len(five),
        "adequacy_rate_five_pattern": rate(five),
        "by_classifier_label": by_label,
        "by_turns": by_turns,
        # -- adequacy against the same rater's blind judgment
        "n_blind_and_reveal": len(both),
        "blind_agreement": blind_agreement,
        "adequacy_over_same_items": adequacy_over_both,
        "permissiveness_gap": (
            adequacy_over_both - blind_agreement
            if both and adequacy_over_both is not None
            else None
        ),
        "n_concordant": len(concordant),
        "adequacy_when_blind_agreed": rate(concordant),
        "n_discordant": len(discordant),
        "adequacy_when_blind_differed": rate(discordant),
    }
