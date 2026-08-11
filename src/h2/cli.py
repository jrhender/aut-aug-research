"""`h2-analyze`: the H2 test, from a label file and the frozen draw."""

import argparse
import json
from pathlib import Path

from h1.classifier.dataset import file_sha256, load_draw
from h2.aei import AEI_CSV, augmentation_shares, source_note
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
    ap.add_argument(
        "--no-verify-hash",
        action="store_true",
        help="skip the draw-hash check against the label header (fixtures only)",
    )
    ap.add_argument("--out", default=None, help="write JSON here as well as stdout")
    args = ap.parse_args(argv)

    from h2.shares import load_labels

    label_header, labels = load_labels(args.labels)
    # The draw hash is the pre-registration anchor (design spec §6.3): labels
    # join to the draw on sample_id alone, so nothing else would catch a label
    # file produced against a different draw whose sample_ids happen to
    # overlap. h1-classify already wrote its draw_sha256 into the label
    # header; that is what gets checked here.
    if not args.no_verify_hash:
        label_hash = label_header.get("draw_sha256")
        draw_hash = file_sha256(args.sample)
        if label_hash != draw_hash:
            raise SystemExit(
                f"{args.labels}: labels were produced against draw_sha256 "
                f"{label_hash}, but {args.sample} hashes to {draw_hash}. "
                "These labels were not produced against this draw; pass "
                "--no-verify-hash only for fixtures."
            )
    # expected_sha256=None: the hash was already checked above, against the
    # label header rather than a hard-coded constant, which is what makes
    # this usable against any draw, not just the H1 sample.
    _, records = load_draw(args.sample, expected_sha256=None)
    comparator = augmentation_shares(args.aei_csv)

    result = report(labels, records, comparator, quota=args.quota)
    result["comparator"] = source_note(args.aei_csv)
    text = json.dumps(result, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
