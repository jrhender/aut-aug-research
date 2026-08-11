# Classifier run — runbook

Produces a `classifier_labels` file for the reveal phase (harness spec §5.2).

**The H1 runs have been performed.** Two judges over the frozen draw on
2026-08-10, zero parse errors each; `2026-08-10-ai-judge-run-handoff.md` records
the run ids, the artifacts, and the pre-registered choice of which one backs the
reveal. This runbook is now for a *further* run — a new judge, or a re-run of a
lost artifact — and the pre-registration warnings below apply with more force,
not less, because the existing judges' labels can already be seen.

Every command below is prefixed `uv run`: `h1-classify` is a console script of
this project, not something on your PATH. `uv run` also resolves the
environment first, so it works from a clean checkout.

## Pre-flight

```bash
uv sync
sha256sum out/sample.jsonl    # macOS: shasum -a 256
uv run python -c "from h1.classifier.prompt import prompt_version; print(prompt_version())"
```

- The draw hash must be
  `bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9`. The run
  checks it too and refuses to proceed otherwise — this is just so you know
  before spending anything.
- Note the `prompt_version`; it goes in the output filename. Today it is
  `ee587f1ca019`. If it differs, the prompt asset changed and every earlier
  label set is against a different instrument.
- `openrouter.ai` must be allowed by the network policy, and
  `OPENROUTER_API_KEY` must be exported.
- **Decide and write down the judge model list now**, before any labels exist.
  Section "More than one judge model" below explains why this is not optional.
- **There is no resume.** A run that dies is re-run from scratch to a *new*
  output path; the writer refuses to overwrite. Inspect's own log keeps the
  partial run, so nothing is lost by re-running.

## Smoke test first

```bash
uv run h1-classify --sample out/sample.jsonl --out /tmp/smoke.jsonl \
    --model mockllm/model --threshold 1.0
```

Confirms wiring without spending tokens. `mockllm` returns a fixed string that
does not parse, so every label comes back `parse_error` — `--threshold 1.0` is
what stops that from exiting non-zero. A clean exit here means the draw
loaded, the prompt filled, and the writer ran; it says nothing about label
quality. Delete the output afterwards; the writer refuses to overwrite.

**This command needs network access, despite using `mockllm`.** With
inspect_ai 0.3.252, a `mockllm` generate whose output carries no usage falls
through to `count_tokens`, which calls `tiktoken.get_encoding("o200k_base")`
and fetches the encoding from `openaipublic.blob.core.windows.net`. Where that
host is blocked — the default-deny sandbox policy, for one — every sample
fails and the run reports:

```
the run never reached 269 of the draw's 296 samples; the eval was abandoned early.
27 of the 27 samples the run reached produced no score and have no label: ...
```

That is the guard working, not a wiring defect, but it means the smoke test
cannot validate wiring in a network-restricted environment. The test suite is
unaffected: it injects a callable `custom_outputs`, which takes a different
`mockllm` branch that never counts tokens. Either allow that host, or take
`uv run pytest tests/classifier -q` as the offline wiring check — it covers
loader, prompt, renderer, parser, scorer, writer and CLI end to end.

## What a non-zero exit means

Three independent conditions fail a run, and the messages print in this order:

1. **The run did not reach the whole draw.** Inspect abandoned the eval early.
   The label set does not cover the draw and would silently become a set of
   reveal-phase exclusions.
2. **Samples reached the log with no score.** Eval failures — transport, rate
   limit, context overflow — not `parse_error`, and never recorded as labels.
   Read the `.eval` log for the cause.
3. **The `parse_error` rate exceeded the threshold.**

Read them in that order. The `parse_error` report's denominator counts only
samples that scored, so on a badly failed run it says `0/0 (0.0%)` — true, and
meaningless on its own.

The label file is written even when the run is rejected: exit 1 means "do not
import this", not "there is nothing to diagnose".

## The real run

Judge models are reached through **OpenRouter**, so one key covers every judge
in a multi-model panel:

```bash
export OPENROUTER_API_KEY=...
uv run h1-classify \
    --sample out/sample.jsonl \
    --out out/classifier_labels__openrouter-anthropic-claude-sonnet-5__ee587f1ca019.jsonl \
    --model openrouter/anthropic/claude-sonnet-5
```

Model ids are `openrouter/<vendor>/<model>`. Inspect 0.3.252 ships the
provider; `openrouter.ai` must be allowed by the network policy.

**Shipping the provider is not the same as it working.** Inspect gates
OpenRouter behind `validate_openai_client("OpenRouter API")`, so without the
`openai` package the provider is inert — and it fails in the worst way
available: the `PrerequisiteError` is raised inside `inspect_ai.eval`, which
`cli.py` calls with `display="none"`, so the process exits 1 having printed
nothing on either stream. `openai>=1.0` is a declared dependency as of
2026-08-10, so `uv sync` covers it. If `h1-classify` ever exits non-zero and
silent, suspect a swallowed `PrerequisiteError` before anything else and re-run
outside `display="none"` to see it.

296 samples, each producing a `<thinking>` block. Inspect parallelizes.
Eval logs land in `logs/` unless `--log-dir` says otherwise; they are
gitignored, because a `.eval` holds the full prompt and completion for every
one of the 296 conversations, not just the labels.

### Cost, before you spend it

**Cost and runtime for a full run are unmeasured.** 296 conversations, each
with a `<thinking>` block, against a corpus whose turn counts reach 294. Probe
it on a slice before committing to a panel of judges:

```bash
head -21 out/sample.jsonl > /tmp/probe.jsonl        # header + 20 samples
uv run h1-classify --sample /tmp/probe.jsonl --out /tmp/probe-labels.jsonl \
    --model openrouter/anthropic/claude-sonnet-5 --no-verify-hash
```

`--no-verify-hash` is required because a truncated draw does not match the
pinned SHA-256 — which is the point of the check. **A probe run is never
imported**: its header carries the wrong `draw_sha256`, so rule 5 below rejects
it, by design. Read the cost off your OpenRouter dashboard and multiply by
~15. The first 21 lines are the header plus the 20 lowest `draw_order`
samples, which is a nested prefix of the draw rather than an arbitrary slice —
though note it is *not* turn-count representative, and the long tail is where
the tokens are.

Exit code 1 means the parse-failure rate exceeded 5%. **Do not import a run
that exited non-zero.** Read the breakdown on stderr first: a flat failure
distribution is a nuisance, one concentrated in the high turn-count buckets is
a bias, because the long tail is where `Task Iteration` and `Feedback Loop`
live.

### What OpenRouter costs you in provenance

OpenRouter is a router, not a model. It picks an upstream — Anthropic-direct,
Bedrock, Vertex, and for open-weight models a pool of hosts at differing
quantizations — per request, and may fall back mid-run. The consequence for
this instrument:

**`model_id` records the OpenRouter slug you asked for, not the backend that
served each sample.** Two runs stamped `openrouter/anthropic/claude-sonnet-5`
may have been answered by different infrastructure, and a single run may be
internally mixed. That weakens the provenance the run header exists to
provide, and it is exactly the confound section 8.6 of the spec warns about
for prompt and renderer versions — a difference that reads as a model effect
while being nothing of the sort.

It matters most for open-weight judges, where quantization varies by host, and
least for `openrouter/anthropic/*`, where the upstreams serve the same weights.

**Pin the backend with `--model-arg`.** Inspect's OpenRouter provider takes
`provider` (a routing-preference dict) and `models` (a fallback list); the flag
is repeatable and each value is parsed as JSON:

```bash
uv run h1-classify \
    --sample out/sample.jsonl \
    --out out/classifier_labels__openrouter-anthropic-claude-sonnet-5__ee587f1ca019.jsonl \
    --model openrouter/anthropic/claude-sonnet-5 \
    --model-arg 'provider={"order":["Anthropic"],"allow_fallbacks":false}'
```

**`order` names the upstream, so it is vendor-specific — copying this example
across vendors pins nothing.** For `openrouter/openai/gpt-5.6-*` the upstreams
are OpenAI, Azure and (for terra) Amazon Bedrock, so the equivalent is
`provider={"order":["OpenAI"],"allow_fallbacks":false}`, which is what both
runs of 2026-08-10 used. An `order` naming a vendor that does not serve the
model leaves `allow_fallbacks: false` to fail the run rather than pin it.

`allow_fallbacks: false` is the load-bearing half. Without it OpenRouter may
reroute mid-run when the preferred upstream is busy, which is the failure this
is meant to exclude — an order preference alone is a hint, not a pin. The
trade is availability: a pinned run fails where an unpinned one would have
silently degraded, and that is the right way round for an instrument.

The resolved model args are written into the run header under `model_params`,
so a pinned backend is provable after the fact — recording that you pinned it
is the point, and a header omitting it leaves the run as unattributable as an
unpinned one. Values whose names look like credentials are redacted there,
since headers get shared.

Whichever you choose, choose it once and for the whole panel. A run pinned to
Anthropic-direct against one left to route freely is not a model comparison.
If you leave the backend unpinned, say so in the writeup rather than implying
a clean comparison.

`<prompt_version>` is the 12 hex characters `h1-classify` prints in the header;
`uv run python -c "from h1.classifier.prompt import prompt_version;
print(prompt_version())"` gives it up front. The filename is a convenience — the
header inside the file is authoritative and no tool parses the path — but with
several judge models the alternative is N files called
`classifier_labels.jsonl`, told apart only by a directory a human picked.

## More than one judge model

Run `h1-classify` once per model, to one file each. The database holds them all:
`classifier_labels` is keyed `(sample_id, run_id)` with the run's provenance in
`classifier_runs` (classifier spec section 8.3).

Two things to fix **before** the first run, not after:

- **The model list is pre-registered.** Adding a judge once you have seen the
  others disagree with the raters, and reporting the one that agrees best, is
  model shopping.
- **The instrument is held fixed.** Do not edit the prompt asset between runs.
  `prompt_version` and `renderer_version` are in every header precisely so a
  comparison can prove it, and a difference there reads as a model effect while
  being nothing of the sort.

Each run has its own parse-failure set, so each has its own effective *n*, and a
judge-vs-judge comparison runs over the intersection. Report that number — it is
smaller than either run's own.

Judge-vs-judge needs no rater time and no reveal phase: two label files and
`sample_id` are enough.

A weaker judge fails to parse more often, so the threshold can reject one arm of
a sweep while the others pass. That is the guard working — but note the runs are
then not equally powered, and the samples the weak judge lost are plausibly the
hard ones.

## Importing into ratings.sqlite

    uv run h1-import-labels --dry-run out/classifier_labels__*.jsonl
    uv run h1-import-labels out/classifier_labels__*.jsonl
    uv run h1-import-labels --set-reveal-run <RUN_ID>

`--db` defaults to `out/ratings.sqlite`. A dry run makes every check and writes
nothing; a refusal exits 1 with the reason on stderr and leaves the store
untouched, because the whole import is one transaction.

Registering the revealed run is a separate command from importing, on purpose:
storing every judge is routine, and naming the one a rater will see cannot be
taken back. Both H1 runs were imported on 2026-08-10 and `reveal_run_id` is
`XJD4hcudThF7XaRDExMiAj` (luna-pro) — attempting to change it now raises.

The importer enforces five rules from classifier spec section 8:

1. **Skip `parse_error` rows.** `classifier_labels.label` is `NOT NULL` and the
   reveal screen renders whatever it finds; asking a rater whether
   `parse_error` is the best categorization has no meaningful answer. Skipping
   composes with the existing gate — a sample with no row is refused for phase
   2 automatically. Report how many were skipped; they leave the phase-2
   denominator.
2. **Import after the blind phase finishes.** Blinding makes a mid-phase import
   safe and is tested, but there is no gain in spending that guarantee.
   Already satisfied: the blind phase completed 2026-08-09 and H1 ships
   single-rater (`h1-implementation-decisions.md` §7).
3. **Many runs per database, one revealed.** `classifier_labels` is keyed
   `(sample_id, run_id)`, so every judge model can be stored. `out/ratings.sqlite`
   was rebuilt to that shape on 2026-08-10 — it had been created from a checkout
   predating the change, and `CREATE TABLE IF NOT EXISTS` does not migrate. Any
   *other* store, including a copy taken before that date, still needs
   `scripts/prepare_reveal_store.py` run against it first. Phase 2 shows one
   label, and which run that is goes in `run_config['reveal_run_id']`, immutable
   once set. It is a pre-registration decision, fixed before rating: choosing
   after seeing the labels lets the comparator be picked for a favourable
   number, and with five judges stored that is a five-way choice.
4. **Do not filter `None` labels.** Asking whether `None` was the best
   categorization is a question the prompt's own "use `None` liberally"
   instruction invites. Dropping those items restricts adequacy to the
   classifier's confident cases and inflates it.
5. **Check the file against itself and the store.** The header's `draw_sha256`
   must equal `run_config['sample_sha256']` — labels for conversations that are
   not in this database are unjoinable, not merely incomparable. Every record's
   `model_id` and `prompt_version` must equal the header's; a disagreement means
   the file was hand-edited or two runs were concatenated, and the importer
   refuses it rather than picking a winner.

## Provenance

The header line records `model_id`, `prompt_version`, `renderer_version`,
`run_id`, and the SHA-256 of the draw it ran against — it is exactly the
`classifier_runs` row. `run_id` joins back to the Inspect `.eval` log under
`logs/`, which holds the full prompt and completion per sample, and is what
distinguishes one judge's labels from another's in both the file and the
database.
