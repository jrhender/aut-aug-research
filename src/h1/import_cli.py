"""Import classifier label files into the rating store, and register the
run that phase 2 reveals.

    uv run h1-import-labels out/classifier_labels__*.jsonl
    uv run h1-import-labels --set-reveal-run XJD4hcudThF7XaRDExMiAj

Importing and registering are separate acts on purpose. Storing every judge is
routine; naming the one a rater will see is a pre-registration commitment that
cannot be taken back, so it does not happen as a side effect of loading a file.
"""

import argparse
import json
import sys
from pathlib import Path

from h1.db import connect, reveal_run_id, set_reveal_run
from h1.import_labels import import_labels

DEFAULT_DB = "out/ratings.sqlite"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("label_file", nargs="*", type=Path)
    parser.add_argument("--db", default=DEFAULT_DB, type=Path)
    parser.add_argument(
        "--set-reveal-run",
        metavar="RUN_ID",
        help="register the run phase 2 reveals; immutable once set",
    )
    parser.add_argument(
        "--allow-incomplete-blind",
        action="store_true",
        help="import while blind rating is unfinished (rule 2 says do not)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate every file and report, writing nothing",
    )
    return parser


def _report(result: dict) -> None:
    print(f"{result['run_id']}  {result['model_id']}")
    print(
        f"  imported {result['imported']} labels, "
        f"skipped {result['skipped_parse_error']} parse_error, "
        f"phase-2 denominator {result['phase2_denominator']}/{result['draw_size']}"
    )
    if result["skipped_parse_error"]:
        # Named, not just counted: these samples leave the phase-2 denominator,
        # and which ones they are decides whether that is a nuisance or a bias.
        print(f"  skipped sample_ids: {result['skipped_sample_ids']}")
    if result["uncovered"]:
        print(
            f"  WARNING: {result['uncovered']} of the draw's "
            f"{result['draw_size']} samples have no record in this file at all"
        )
    print(f"  labels: {json.dumps(result['label_counts'])}")


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    if not args.label_file and not args.set_reveal_run:
        _parser().error("nothing to do: give a label file, or --set-reveal-run")
    if not args.db.exists():
        print(f"no such database: {args.db}", file=sys.stderr)
        return 1

    conn = connect(args.db)

    # A dry run writes nothing, so the store cannot tell it that two files in
    # the same invocation claim one run_id -- the duplicate check would pass
    # for both and the real import would then fail on the second. Tracked here
    # instead, so a dry run predicts the real run rather than flattering it.
    seen_run_ids: dict[str, Path] = {}

    for path in args.label_file:
        try:
            result = import_labels(
                conn,
                path,
                allow_incomplete_blind=args.allow_incomplete_blind,
                dry_run=args.dry_run,
            )
            if args.dry_run and result["run_id"] in seen_run_ids:
                raise ValueError(
                    f"run {result['run_id']!r} is also claimed by "
                    f"{seen_run_ids[result['run_id']]}"
                )
            seen_run_ids[result["run_id"]] = path
            _report(result)
            if args.dry_run:
                print("  (dry run: nothing written)")
        except ValueError as error:
            print(f"refused {path}: {error}", file=sys.stderr)
            return 1

    if args.set_reveal_run:
        if args.dry_run:
            print(f"(dry run) would register reveal_run_id={args.set_reveal_run}")
        else:
            try:
                set_reveal_run(conn, args.set_reveal_run)
            except ValueError as error:
                print(f"refused: {error}", file=sys.stderr)
                return 1
            print(f"reveal_run_id = {reveal_run_id(conn)} (immutable)")

    return 0


def cli() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    cli()
