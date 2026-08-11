"""Run the classifier over the frozen draw and write its labels.

Driven programmatically rather than through `inspect eval` because the run has
post-processing: labels are written on the harness's schema, and the
parse-failure rate gates the exit code.
"""

import argparse
import json
import sys

import inspect_ai

import h1
from h1.classifier.dataset import DRAW_PATH, DRAW_SHA256, file_sha256, load_draw
from h1.classifier.output import run_header, write_labels
from h1.classifier.parse import PARSE_ERROR
from h1.classifier.prompt import prompt_version
from h1.classifier.render import RENDERER_VERSION
from h1.classifier.report import DEFAULT_THRESHOLD, format_report, parse_error_report
from h1.classifier.task import collaboration_pattern


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Classify the frozen draw with the verbatim AEI prompt."
    )
    parser.add_argument("--sample", default=str(DRAW_PATH), help="frozen draw jsonl")
    parser.add_argument("--out", required=True, help="classifier_labels.jsonl to write")
    parser.add_argument("--model", required=True, help="Inspect model id")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--log-dir", default="logs", help="Inspect .eval log directory")
    parser.add_argument(
        "--no-verify-hash",
        action="store_true",
        help="skip the frozen-draw hash check (fixtures and dry runs only)",
    )
    parser.add_argument(
        "--expect-sha256",
        default=None,
        metavar="HEX",
        help="pin --sample to this SHA-256 instead of the H1 draw's. Required "
        "for any draw other than out/sample.jsonl; --no-verify-hash disables "
        "checking altogether and is for fixtures only.",
    )
    parser.add_argument(
        "--model-arg",
        action="append",
        default=[],
        metavar="KEY=JSON",
        help="provider-specific model argument, repeatable. The value is parsed "
        "as JSON, falling back to a bare string. Pin OpenRouter's backend with "
        '--model-arg \'provider={"order":["Anthropic"],"allow_fallbacks":false}\'',
    )
    return parser


# Anything whose name suggests a credential. Model args reach the run header so
# that a pinned backend is provable after the fact, and headers are shared
# artifacts -- an api_key passed this way must not ride along into one.
_SECRET_HINTS = ("key", "token", "secret", "password", "credential")


def expected_sha256(args) -> str | None:
    """The digest --sample must match, or None to skip the check.

    Three-way rather than two, because H2 draws its own frozen sample: the
    default must stay H1's published hash, an explicit --expect-sha256 must
    redirect the guard rather than remove it, and --no-verify-hash must remain
    the only way to have no guard at all.
    """
    if args.no_verify_hash:
        return None
    return args.expect_sha256 or DRAW_SHA256


def parse_model_args(pairs) -> dict:
    """`KEY=JSON` strings to a dict, as Inspect's own `-M` flag accepts.

    JSON because the arguments worth passing are structured: OpenRouter's
    `provider` is a dict and its `models` is a list. A value that is not valid
    JSON is kept as a string, so simple cases need no shell quoting.
    """
    args = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        if not sep or not key:
            raise ValueError(f"--model-arg must be KEY=VALUE, got {pair!r}")
        try:
            args[key] = json.loads(raw)
        except json.JSONDecodeError:
            args[key] = raw
    return args


def redact_model_args(model_args: dict) -> dict:
    """Credential-looking values masked, for the run header."""
    return {
        key: ("<redacted>" if any(h in key.lower() for h in _SECRET_HINTS) else value)
        for key, value in model_args.items()
    }


def main(argv=None, model_args=None) -> int:
    """`model_args` is an injection seam for tests; there is no CLI flag for it."""
    args = _parser().parse_args(argv)
    expected = expected_sha256(args)

    # CLI args first so the test seam can override them; only the CLI's reach the
    # header, since the seam's values are callables and not serializable.
    cli_model_args = parse_model_args(args.model_arg)
    resolved_model_args = {**cli_model_args, **(model_args or {})}

    # eval() has no `temperature` parameter; it reaches GenerateConfig via **kwargs
    # and is recorded at log.plan.config.temperature.
    logs = inspect_ai.eval(
        collaboration_pattern(sample_path=args.sample, expected_sha256=expected),
        model=args.model,
        model_args=resolved_model_args,
        temperature=args.temperature,
        display="none",
        log_dir=args.log_dir,
    )
    log = logs[0]

    # Inspect abandons an eval once enough samples error, so a failed run
    # reaches here with a log shorter than the draw. Spec section 5.1 has this
    # component classify the *full* draw -- a short label file would silently
    # become a set of reveal-phase exclusions -- so a missing sample is as much
    # a rejection as a missing score.
    _header, drawn = load_draw(args.sample, expected_sha256=expected)
    missing = len(drawn) - len(log.samples)

    records = []
    errored = []
    for sample in log.samples:
        # A sample whose generate() failed -- transport error, rate limit, a
        # context-window overflow on the long tail -- reaches the log with no
        # score at all. It is NOT a parse_error: spec section 9 keeps transport
        # failures out of the label vocabulary, and section 7's reasoning about
        # never merging distinct failure modes applies just as much here. It is
        # also not something to drop quietly, so it is counted, named on stderr,
        # and forces a non-zero exit however few there are.
        if not sample.scores:
            errored.append(sample.id)
            continue
        score = next(iter(sample.scores.values()))
        records.append(
            {
                "sample_id": sample.id,
                "label": score.value,
                "model_id": log.eval.model,
                "prompt_version": prompt_version(),
                "run_id": log.eval.run_id,
                "thinking": score.metadata.get("thinking"),
                "raw_completion": (
                    score.metadata.get("raw_completion")
                    if score.value == PARSE_ERROR
                    else None
                ),
                # carried for the report, not written to the file
                "n_turns": sample.metadata["n_turns"],
                "gwa_id": sample.metadata["gwa_id"],
            }
        )

    # Before the report, not after: the report's denominator counts only scored
    # samples, so on a badly failed run it reads "0/0 (0.0%)" -- reassuring, and
    # meaningless -- unless the reader already knows what is missing from it.
    if missing:
        print(
            f"the run never reached {missing} of the draw's {len(drawn)} samples; "
            "the eval was abandoned early. This label set does not cover the "
            "full draw.",
            file=sys.stderr,
        )
    if errored:
        shown = ", ".join(errored[:5])
        more = f" (+{len(errored) - 5} more)" if len(errored) > 5 else ""
        print(
            f"{len(errored)} of the {len(log.samples)} samples the run reached "
            f"produced no score and have no label: {shown}{more}. These are eval "
            "failures, not parse_error -- read the .eval log for the cause.",
            file=sys.stderr,
        )

    report = parse_error_report(records, threshold=args.threshold)
    print(format_report(report), file=sys.stderr)

    header = run_header(
        model_id=log.eval.model,
        # The model args are here so a pinned backend is provable after the
        # fact. Recording that you asked for one is the whole point of pinning;
        # a header that omits it leaves the run as unattributable as an
        # unpinned one.
        model_params={
            "temperature": args.temperature,
            "model_args": redact_model_args(cli_model_args),
        },
        prompt_version=prompt_version(),
        renderer_version=RENDERER_VERSION,
        run_id=log.eval.run_id,
        draw_sha256=file_sha256(args.sample),
        inspect_version=inspect_ai.__version__,
        h1_version=h1.__version__,
    )
    # Written even when the run is rejected below: exit 1 means "do not import
    # this", not "there is nothing to diagnose".
    write_labels(args.out, header, records)

    ok = not errored and not missing
    if report["over_threshold"]:
        print(
            f"parse_error rate {report['rate']:.1%} exceeds "
            f"{report['threshold']:.1%}; do not trust this run",
            file=sys.stderr,
        )
        ok = False
    return 0 if ok else 1


def cli() -> None:
    raise SystemExit(main())
