"""Judge-vs-judge agreement between two classifier label files.

Needs no rater time and no reveal phase: two label files and `sample_id` are
enough (classifier runbook, "More than one judge model"). This is the check
that says whether swapping the judge model would move the labels, and it is
answerable before anyone has been shown a single one.

Three things this reports that a bare agreement percentage hides:

- **The intersection.** Each run carries its own `parse_error` set, so each has
  its own effective *n*. The comparison runs over the samples both runs
  labelled, and that number is smaller than either run's own. It is printed
  first because every figure below is conditioned on it.
- **Cohen's kappa alongside raw agreement.** The label distribution is heavily
  skewed -- `Directive` alone is roughly two thirds of the draw -- so two
  judges that agree on nothing but the majority class still post a high raw
  agreement. Kappa nets out the agreement that the marginals alone would
  produce.
- **Disagreement by turn count.** A flat disagreement profile is a nuisance;
  one concentrated in the long tail is a bias, because that is where
  `Task Iteration` and `Feedback Loop` live. Same reasoning the parse-error
  report uses for the same buckets.

The instrument must be held fixed across the runs being compared. A difference
in `prompt_version` or `renderer_version` reads as a model effect while being
nothing of the sort (classifier spec section 8.6), so a mismatch is refused
rather than reported.

    uv run python scripts/compare_judges.py \
        out/classifier_labels__<a>__<version>.jsonl \
        out/classifier_labels__<b>__<version>.jsonl
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

PARSE_ERROR = "parse_error"

# The report's turn-count buckets, matching h1.classifier.report so the
# disagreement profile lines up with the parse-error profile it sits beside.
BUCKETS = ((1, 1, "1"), (2, 3, "2-3"), (4, 10, "4-10"), (11, None, "11+"))


def load(path):
    """A label file to (header, {sample_id: label})."""
    lines = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    header, records = lines[0], lines[1:]
    if header.get("record_type") != "header":
        raise SystemExit(f"{path}: first line is not a header record")
    return header, {r["sample_id"]: r["label"] for r in records}


def bucket_of(n_turns):
    for low, high, name in BUCKETS:
        if n_turns >= low and (high is None or n_turns <= high):
            return name
    return "?"


def turn_counts(sample_path):
    """sample_id -> n_turns, for the disagreement profile."""
    counts = {}
    for line in Path(sample_path).read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("record_type") == "sample":
            # `sample_id`, not `conversation_hash`: the draw carries both, and the
            # label files are keyed on the former. Joining on the hash silently
            # matches nothing and prints an empty profile rather than failing.
            counts[rec["sample_id"]] = rec["n_turns"]
    return counts


def cohens_kappa(pairs):
    """(po - pe) / (1 - pe) over the observed label marginals.

    Returns None when pe == 1, which happens only if both judges emitted a
    single label for every sample: agreement is then total and undefined
    rather than perfect, and reporting 0.0 or 1.0 would both mislead.
    """
    n = len(pairs)
    po = sum(1 for a, b in pairs if a == b) / n
    marg_a, marg_b = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum((marg_a[k] / n) * (marg_b[k] / n) for k in set(marg_a) | set(marg_b))
    if pe == 1:
        return None
    return (po - pe) / (1 - pe)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file_a")
    parser.add_argument("file_b")
    parser.add_argument("--sample", default="out/sample.jsonl", help="draw, for turn counts")
    args = parser.parse_args(argv)

    header_a, labels_a = load(args.file_a)
    header_b, labels_b = load(args.file_b)

    for field in ("prompt_version", "renderer_version", "draw_sha256"):
        if header_a[field] != header_b[field]:
            raise SystemExit(
                f"refusing to compare: {field} differs "
                f"({header_a[field]!r} vs {header_b[field]!r}). These runs used "
                "different instruments, and the difference would read as a model "
                "effect while being nothing of the sort."
            )

    name_a, name_b = header_a["model_id"], header_b["model_id"]
    print(f"A: {name_a}\n   run_id {header_a['run_id']}, n={len(labels_a)}")
    print(f"B: {name_b}\n   run_id {header_b['run_id']}, n={len(labels_b)}")
    print(f"instrument: prompt {header_a['prompt_version']}, renderer {header_a['renderer_version']}")
    print()

    # The intersection, and what each side lost getting to it.
    shared = set(labels_a) & set(labels_b)
    usable = sorted(
        s for s in shared if labels_a[s] != PARSE_ERROR and labels_b[s] != PARSE_ERROR
    )
    dropped_a = sum(1 for s in shared if labels_a[s] == PARSE_ERROR)
    dropped_b = sum(1 for s in shared if labels_b[s] == PARSE_ERROR)
    print(f"sample_ids in both files: {len(shared)}")
    print(f"  dropped, parse_error in A: {dropped_a}")
    print(f"  dropped, parse_error in B: {dropped_b}")
    print(f"EFFECTIVE n (the comparison runs over this): {len(usable)}")
    print()
    if not usable:
        raise SystemExit("nothing to compare")

    pairs = [(labels_a[s], labels_b[s]) for s in usable]
    agree = sum(1 for a, b in pairs if a == b)
    kappa = cohens_kappa(pairs)
    print(f"raw agreement: {agree}/{len(pairs)} ({agree / len(pairs):.1%})")
    print(
        "Cohen's kappa: undefined (both judges emitted one label throughout)"
        if kappa is None
        else f"Cohen's kappa: {kappa:.3f}"
    )
    print()

    # Marginals side by side: two judges can post identical distributions while
    # disagreeing sample by sample, so this is a different claim from agreement.
    labels = sorted(set(a for a, _ in pairs) | set(b for _, b in pairs))
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    print(f"{'label':<18}{'A':>8}{'B':>8}{'delta':>8}")
    for label in labels:
        print(f"{label:<18}{ca[label]:>8}{cb[label]:>8}{cb[label] - ca[label]:>+8}")
    print()

    print("confusion (rows = A, cols = B)")
    width = max(len(x) for x in labels) + 2
    print(" " * width + "".join(f"{x[:7]:>9}" for x in labels))
    confusion = Counter(pairs)
    for ra in labels:
        cells = "".join(f"{confusion[(ra, rb)]:>9}" for rb in labels)
        print(f"{ra:<{width}}{cells}")
    print()

    print("per-label: how often A's label survives in B")
    for label in labels:
        n = ca[label]
        if n:
            kept = confusion[(label, label)]
            print(f"  {label:<18}{kept:>4}/{n:<4} {kept / n:>6.1%}")
    print()

    counts = turn_counts(args.sample)
    matched = sum(1 for s in usable if s in counts)
    if not matched:
        print(
            f"disagreement by turn count: skipped, no sample_id in {args.sample} "
            "matched the label files.",
            file=sys.stderr,
        )
    else:
        if matched < len(usable):
            print(f"note: turn counts found for {matched}/{len(usable)} samples")
        print("disagreement by turn count")
        per = {}
        for sample_id, (a, b) in zip(usable, pairs):
            name = bucket_of(counts.get(sample_id, 0))
            tot, dis = per.get(name, (0, 0))
            per[name] = (tot + 1, dis + (a != b))
        for _, _, name in BUCKETS:
            if name in per:
                tot, dis = per[name]
                print(f"  {name:>6}  {dis:>3}/{tot:<4} {dis / tot:>6.1%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
