"""`h2-analyze`: the H2 test, from a label file and the frozen draw."""

import argparse
import json
from pathlib import Path

from h1.classifier.dataset import load_draw
from h2.aei import AEI_CSV, SOURCE_NOTE, augmentation_shares
from h2.analysis import report
from h2.draw import FLOOR


def cli(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the H2 rank-correlation test.")
    ap.add_argument("--labels", required=True, help="classifier label jsonl")
    ap.add_argument("--sample", default="out/h2_sample.jsonl", help="the frozen draw")
    ap.add_argument("--aei-csv", default=AEI_CSV)
    ap.add_argument(
        "--quota",
        type=int,
        default=FLOOR,
        help="equal-quota depth per task; the pre-registered primary is the floor",
    )
    ap.add_argument("--out", default=None, help="write JSON here as well as stdout")
    args = ap.parse_args(argv)

    from h2.shares import load_labels

    _, labels = load_labels(args.labels)
    # expected_sha256=None: the draw's own hash is recorded in the label file's
    # header, and h1-classify has already checked it. Re-pinning it here would
    # hard-code H2's digest into a second place.
    _, records = load_draw(args.sample, expected_sha256=None)
    comparator = augmentation_shares(args.aei_csv)

    result = report(labels, records, comparator, quota=args.quota)
    result["comparator"] = SOURCE_NOTE
    text = json.dumps(result, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
