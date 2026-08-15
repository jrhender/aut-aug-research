# H2 classification run — runbook

Produces the H2 rank-correlation test (design doc
`docs/superpowers/specs/2026-08-10-h2-classification-design.md`): draw a
task-stratified sample from OEI, classify it with the same AEI collaboration
pattern prompt H1 uses, and compare per-task augmentation share against AEI's
published figures. **No SQLite is involved anywhere in this pipeline** — see
"What must never happen" at the end.

This is the operational counterpart to `classifier-runbook.md`; that
document's rules about non-zero exits, OpenRouter provenance, and backend
pinning apply here unchanged and are not repeated in full. This note covers
what is different about H2: its own draw, its own scale, and its own
analysis CLI.

Every command below is prefixed `uv run`, same reason as the existing
runbook: `h2-draw`, `h2-analyze`, and `h1-classify` are console scripts of
this project, not things on your PATH, and `uv run` resolves the environment
first so it works from a clean checkout.

**Environment note.** In this environment `uv run` fails to initialise
without a cache override:

```bash
UV_CACHE_DIR=/Users/john/code/jrhender/aut-aug-research/.uv-cache uv run ...
```

Export it once (`export UV_CACHE_DIR=/Users/john/code/jrhender/aut-aug-research/.uv-cache`)
and the command bodies below can stay plain `uv run`.

## Pre-flight

```bash
uv sync
uv run python -c "from h1.classifier.prompt import prompt_version; print(prompt_version())"
```

- `prompt_version()` must print `ee587f1ca019`. It is the same asset H1 uses
  (`src/h1/prompts/aei_collaboration_pattern.txt`) — H2 reuses the instrument
  rather than writing a new one, so a difference here means the file changed
  and every earlier comparison is against a different prompt.
  `renderer_version` (`1.0.0`) and `temperature` (`0.0`) are likewise fixed by
  the design doc's Global Constraints and are not CLI flags for H1's run — do
  not try to override them.
- `OPENROUTER_API_KEY` must be exported and `openrouter.ai` reachable by the
  network policy — identical requirement to the H1 runbook.
- `aei_claude_ai_2026-06-26.csv` must be present at the repo root (it is the
  default `--aei-csv` for both `h2-draw` and `h2-analyze`, a relative path —
  run these commands from the repo root or pass an explicit path). It is
  ~219 MB; confirm it, don't re-fetch it:

  ```bash
  ls -la aei_claude_ai_2026-06-26.csv
  ```

- The draw's floor, cap and seed (`FLOOR = 25`, `CAP = 50`, `SEED =
  20260810` in `src/h2/draw.py`) are pre-registration constants, not
  operator choices. `h2-draw` exposes `--floor`/`--cap`/`--seed` flags
  purely for testing against a small corpus slice — do not pass them for the
  real draw, and see "What must never happen" below for why revising the
  floor after seeing a result specifically is off the table.

## The draw

```bash
uv run h2-draw \
    --oei-dir /Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad \
    --out out/h2_sample.jsonl
```

This is the same OEI snapshot H1's sampler reads (`docs/superpowers/notes/2026-08-05-oei-format-findings.md`).
Confirm the path still resolves before running — a re-fetched or evicted
Hugging Face cache would silently point `h2-draw` at nothing (it exits with
`no parquet under <dir>`, which at least is loud).

**Pass 1 (the frame) takes ~5 minutes over 17 GB.** `h2-draw` streams two
cheap columns from every shard to build the task-keyed frame, then reopens
shards in pass 2 for only the ~22k selected rows' `conversation` field —
the same two-pass shape as `h1.sampler`, and for the same reason:
`conversation` is ~97% of the corpus on disk. There is no cached frame
manifest (an open question in the design doc, resolved toward re-deriving
for visibility over speed), so this 5-minute pass happens on every
invocation, including a re-run after a lost artifact.

**The draw is immutable.** `write_sample` refuses to overwrite an existing
`--out` path (`FileExistsError`). A re-run goes to a new path, same as H1's
sampler and same as `h1-classify`'s own output.

When it finishes, `h2-draw` prints the header (seed, floor, cap, sampler
version, `oei_dir`, `aei_csv`, `aei_period`, `aei_metric`, `drawn_at`,
`frame_stats`, `n_published_tasks`, `n_selected`, `n_tasks` — everything
except `realized_allocation`, which is still written to the file, just not
echoed). Record that output, then hash the file:

```bash
shasum -a 256 out/h2_sample.jsonl
```

Write the result down — call it `<draw sha256>` below. **Do not invent this
value or copy one from anywhere else.** It does not exist until you have run
the draw, and every downstream command that needs it takes it from what you
recorded here.

## Expected shape

The design doc's measured frame gives **491 tasks, 22,441 conversations**
for floor 25 / cap 50 / seed `20260810`. Check `n_tasks` and `n_selected` in
the printed header against these.

**A materially different count means the frame or the AEI slice changed —
the OEI snapshot moved, or `aei_claude_ai_2026-06-26.csv` was replaced by a
different release — and that must be understood and explained before
anything downstream runs, not silently accepted.** A shape mismatch here
invalidates the "~$9" and "~1 hour" figures below too, since both scale with
`n_selected`.

## Smoke test

```bash
uv run h1-classify \
    --sample out/h2_sample.jsonl \
    --out /tmp/smoke.jsonl \
    --model mockllm/model \
    --threshold 1.0 \
    --no-verify-hash
```

`--no-verify-hash` is required here specifically because `--sample` is
`out/h2_sample.jsonl`, not H1's `out/sample.jsonl` — without it,
`h1-classify` checks the draw against H1's published hash by default and
this would fail before touching the model at all. (You could instead pass
`--expect-sha256 <draw sha256>` once you have it recorded; either is fine
for a smoke test, since its output is never imported into anything.)

Everything the classifier runbook says about this smoke test carries over
unchanged: `mockllm` returns a fixed string that doesn't parse, so every
label comes back `parse_error` and `--threshold 1.0` is what stops that from
exiting non-zero. A clean exit means the draw loaded, the prompt filled, and
the writer ran — nothing about label quality.

**This command needs network access, despite using `mockllm`.** With
inspect_ai 0.3.252, a `mockllm` generate whose output carries no usage falls
through to `count_tokens`, which fetches a tiktoken encoding from
`openaipublic.blob.core.windows.net`. That host is blocked by this
environment's default-deny sandbox policy, so **do not run this command
here** — every sample will fail and the run will report something like:

```
the run never reached 22441 of the draw's 22441 samples; the eval was abandoned early.
```

That's the guard working, not a wiring defect, but it means the smoke test
can't validate wiring in a network-restricted environment. Use the test
suite as the offline wiring check instead:

```bash
uv run pytest tests/h2 tests/classifier -q
```

`tests/h2` covers the frame, the draw, the shares computation, the stats, and
the analysis CLI; `tests/classifier` covers the H1 classifier pipeline H2
reuses unchanged (loader, prompt, renderer, parser, scorer, writer, CLI). The
current baseline is **322 passed, 0 failed** across the full suite.

## The run

```bash
export OPENROUTER_API_KEY=...
uv run h1-classify \
    --sample out/h2_sample.jsonl \
    --out out/h2_labels__openrouter-openai-gpt-5.6-luna__ee587f1ca019.jsonl \
    --model openrouter/openai/gpt-5.6-luna \
    --model-arg 'provider={"order":["OpenAI"],"allow_fallbacks":false}' \
    --expect-sha256 <draw sha256>
```

`<draw sha256>` is what you recorded from `shasum -a 256 out/h2_sample.jsonl`
above.

**`--expect-sha256` is mandatory for this run, and `--no-verify-hash` is not
an acceptable substitute.** `--sample` here is not H1's draw, so the default
check (against H1's published `DRAW_SHA256`) would always fail — but the
fix is to redirect the guard to H2's own hash, not to remove the guard.
`--no-verify-hash` disables checking altogether; it exists for fixtures and
truncated dry runs, not for a run whose labels matter. (If both flags are
given, `--no-verify-hash` wins — `expected_sha256()` in
`src/h1/classifier/cli.py` checks it first — which is one more reason never
to pass it here by habit.)

**`order` names the upstream, and it's vendor-specific.** The value above,
`{"order":["OpenAI"],"allow_fallbacks":false}`, is correct for an
`openai/gpt-5.6-*` model, whose upstreams on OpenRouter are OpenAI, Azure,
and (for terra) Amazon Bedrock. The classifier runbook's own example pins
`["Anthropic"]` for an `anthropic/*` judge — copying that across model
vendors pins nothing: an `order` naming a vendor that doesn't serve the
model leaves `allow_fallbacks: false` to fail the run rather than pin it,
because there is no matching upstream to route to.

The filename follows the classifier runbook's convention
(`<label-prefix>__<model-slug>__<prompt_version>.jsonl`), with `h2_labels`
distinguishing it from H1's `classifier_labels` files in the same `out/`
directory.

**Log volume.** Inspect's `.eval` log holds the full prompt and completion
for every sample. At 296 samples that's inconvenient; at 22,441 it's
substantial — point `--log-dir` somewhere with room if `logs/`'s default
location is constrained, and remember `logs/` is gitignored for exactly this
reason.

## Cost and runtime

**~$9**, at OpenRouter's $0.10 / $0.60 per 1M input/output tokens, against
an estimated ~83M input tokens for the full draw.

**~1 hour is a floor, not an estimate.** The two H1 runs (296 samples each)
completed in 46s and 33s. Linear extrapolation to 22,441 samples gives
roughly an hour, but that extrapolation assumes throughput holds constant —
it won't. Rate limits bite well before 22,441 requests against a single
model, so treat the hour as the best case, not the expected one.

**There is no resume.** A run that dies partway is re-run from scratch to a
new `--out` path — the writer refuses to overwrite, same as the draw. At H1
scale a dead run cost seconds. Here it costs the better part of an hour and
whatever fraction of $9 the dead run burned, plus the same again on the
re-run. There is no partial credit: Inspect's `.eval` keeps the partial log,
but the label file is only written at the end, all at once.

This is not hypothetical. The luna-pro run died at 8,373 of 22,441 samples on
2026-08-11 with 402 errors, and the whole draw was re-run from scratch under
`luna`. Two things about that are worth carrying forward. The label file *was*
written despite the failure — `h1-classify` writes before it exits non-zero,
because exit 1 means "do not import this", not "there is nothing to diagnose" —
which is the only reason those 8,373 labels survived to serve as the second
judge. And rename a dead file to say so: the name
`h2_labels-ABANDONED-402-incomplete-8373of22441.jsonl` is why a partial run
cannot later be mistaken for a complete one at a glance.

**Never cost a run from its `.eval` log.** OpenRouter's token accounting for
these models is unreliable — one run reported 3 input tokens for a
192,950-character prompt. Read actual cost from the OpenRouter dashboard,
not from anything Inspect prints or logs.

## Sensitivity judge

**The second-judge check that ran is not the one §7 pre-registered.** The
design fixes `gpt-5.6-terra` on the 491 rank-0 conversations; what exists is
`gpt-5.6-luna-pro` on 8,373 of them. Both are described below — what ran
first, because that is what the reported number is, then the pre-registered
procedure, which is still unexecuted and still the right thing to run.

### What ran: luna against luna-pro, 8,373 conversations

`out/h2_judge_comparison_luna_vs_lunapro.txt`, produced 2026-08-11:
**94.0% raw agreement, Cohen's κ 0.894**, zero `parse_error` on either side.

Its provenance is an accident of the judge amendment, not a plan.
`gpt-5.6-luna-pro` was H2's pre-registered primary until 2026-08-11 (design
§1.1); its full run died at 8,373 of 22,441 samples with 402 errors and was
kept at `out/h2_labels-ABANDONED-402-incomplete-8373of22441.jsonl`. The judge
was then amended to `luna` on cost grounds, `luna` completed the full draw,
and the dead run's labels — already paid for, already against the same draw
hash and the same `ee587f1ca019` prompt — became the second judge.

```bash
uv run python scripts/compare_judges.py \
    out/h2_labels__openrouter-openai-gpt-5.6-luna__ee587f1ca019.jsonl \
    out/h2_labels-ABANDONED-402-incomplete-8373of22441.jsonl \
    --sample out/h2_sample.jsonl
```

`--sample` is not optional here; see the note under the terra procedure below
for what silently goes missing when it is left at its default.

**Two things make this a stronger check than the pre-registered one, and one
thing makes it weaker. Report all three.**

- It is 17× the conversations (8,373 against 491), so the agreement estimate
  is far tighter.
- It is **task-balanced by construction**, not by luck: `h2-draw`'s
  round-robin ordering means Inspect worked through rank 0 for every task,
  then rank 1, and so on, so the abandoned run holds ranks 0–14 complete for
  all 491 tasks and partial coverage of 15–17. Every task is represented, at
  15–18 conversations each. An abandoned run is not usually a usable
  subsample; this one is, and only because of the draw's ordering.
- **`luna` and `luna-pro` are the same model family from the same vendor.**
  That is the weakness, and it is the whole point of a second judge: terra
  would have varied the model materially, and this does not. A high κ here
  bounds within-family instability and says nothing about how a different
  model family would label the same conversations. Do not report it as
  though it did.

### What was pre-registered: terra on the 491 rank-0 conversations

**Not run.** Kept here because it remains the check the design asks for, and
because running it later costs ~$7 and no new draw.

The design's second-judge check runs on a **491-conversation subsample**,
not a second full draw: the rank-0 conversation of every task, at an
estimated **~$7** rather than another full run -- terra bills $1.00/$6.00
per 1M against luna's $0.10/$0.60, so this slice is not as cheap as its
sample count suggests. This is deliberately cheap and deliberately
pre-registered — the subsample and the model were both fixed on 2026-08-10,
before any label existed, so running it late costs nothing in
pre-registration terms. Do not substitute a different subsample now that the
primary judge's labels are visible; that is the one way to spend what makes
this check worth running.

That subsample is a literal prefix of the draw file, not a separate sample.
`h2-draw`'s round-robin ordering places rank 0 first for every task, then
rank 1 for every task, and so on (`src/h2/draw.py`), so the header line plus
the first 491 sample lines are exactly one conversation per task, all at
`task_rank == 0`:

```bash
head -n 492 out/h2_sample.jsonl > out/h2_sample_rank0.jsonl
```

(1 header line + 491 sample lines = 492.)

```bash
uv run h1-classify \
    --sample out/h2_sample_rank0.jsonl \
    --out out/h2_labels__openrouter-openai-gpt-5.6-terra__ee587f1ca019.jsonl \
    --model openrouter/openai/gpt-5.6-terra \
    --model-arg 'provider={"order":["OpenAI"],"allow_fallbacks":false}' \
    --no-verify-hash
```

`--no-verify-hash` is correct here, not a shortcut: `h2_sample_rank0.jsonl`
is a derived slice of the frozen draw, not the draw itself, so it has no
pinned hash to check against. This is the same reasoning the classifier
runbook uses for its cost-probe slices.

Then compare the two judges:

```bash
uv run python scripts/compare_judges.py \
    out/h2_labels__openrouter-openai-gpt-5.6-luna__ee587f1ca019.jsonl \
    out/h2_labels__openrouter-openai-gpt-5.6-terra__ee587f1ca019.jsonl \
    --sample out/h2_sample.jsonl
```

**Pass `--sample out/h2_sample.jsonl` explicitly — its default is
`out/sample.jsonl`, which is H1's draw**, not H2's. Left at the default, the
turn-count-by-disagreement section silently finds no matching `sample_id`s
and prints a skip notice rather than failing loudly; everything else in the
report (agreement, kappa, marginals, confusion matrix) still works because
those don't need the draw at all, which is exactly what makes the mistake
easy to miss.

The comparison runs over the intersection: every rank-0 `sample_id` labelled
by both judges, which should be all 491 as long as luna's full run
covered the whole draw (`compare_judges.py` reports the intersection size
and any drop from `parse_error` on either side before anything else).

This agreement/kappa check is the whole of the design's second-judge
sensitivity (§9.3) — it needs no new rho computation. If you want one
anyway, `h2-analyze --labels out/h2_labels__openrouter-openai-gpt-5.6-terra__ee587f1ca019.jsonl --quota 1`
will run without complaint, since the subsample's `sample_id`s are exactly
the rank-0 set `--quota 1` selects — but a k=1 per-task share is binary (0
or 100), far noisier than the primary's k=25 estimate, which is presumably
why the design scopes this sensitivity to agreement rather than a second
correlation.

## Analysis

```bash
uv run h2-analyze \
    --labels out/h2_labels__openrouter-openai-gpt-5.6-luna__ee587f1ca019.jsonl \
    --out out/h2_results.json
```

`--sample` defaults to `out/h2_sample.jsonl` and `--quota` defaults to the
pre-registered floor (25) — the primary test needs neither flag.

**`h2-analyze` verifies that the labels were produced against the draw it is
analysing**, and refuses to run when they were not. It compares the
`draw_sha256` in the label file's header — written there by `h1-classify` —
against the SHA-256 of `--sample`, and exits naming both hashes on a
mismatch. That failure is the guard working, not a nuisance: labels and draw
join on `sample_id`, so a mismatched pair does not error naturally, it
silently correlates whatever ids happen to overlap and reports a number for
the wrong sample.

If you hit it, the fix is to pass the draw the labels were actually made
against — not to silence the check. `--no-verify-hash` exists for fixtures
and hand-built slices (the rank-0 sensitivity file above is one), and using
it on a real analysis discards the only evidence tying a published rho to a
pre-registered draw.

What the output means:

- **`rho`, `ci95`** — Spearman correlation between our per-task
  augmentation share and AEI's published share, over the tasks present on
  both sides, with a 95% bootstrap interval resampling *tasks* (not
  conversations — the task is the unit of analysis). `rho` is `null` with
  `rho_undefined` set if fewer than two tasks have a computable share, or if
  either side has zero variance. `ci95_n_skipped` is how many of the 2000
  resamples came back degenerate (no variance on a side) and were excluded
  from the interval — normally 0 or close to it; a large count means the
  interval is built from meaningfully fewer than 2000 estimates.
- **`n_tasks`** — how many tasks the correlation was computed over (≤ 491;
  see the drop lists below for why it can be fewer).
- **`quota`** — the equal-quota depth actually used (25 for the primary
  run).
- **`dropped_no_share`** — tasks where every drawn conversation (within the
  quota window) came back `None` or `parse_error`, leaving no augmentation
  share to compute.
- **`dropped_not_published`** — tasks in the draw that AEI's CSV doesn't
  publish a share for at analysis time. This should normally be empty,
  since `h2-draw` only selects tasks AEI already publishes
  (`eligible_tasks`); a non-empty list here means the AEI CSV changed
  between the draw and the analysis.
- **`per_task`** — per task: `share` (ours), `aei_share` (theirs),
  `n_bucketed` (conversations actually contributing to the share),
  `n_none`, `n_parse_error`. A task's `n_bucketed` can be below its quota —
  that's the denominator transparency the design calls for, not a bug.
- **`ceiling`** — split-half reliability of our own share (§9.2): halves
  taken by rank parity, correlated, then stepped up from half-depth to full
  depth by Spearman-Brown. This estimates how much of any rho gap is our
  own instrument noise, separate from a real disagreement with AEI.
  `reliability_ci95` is that reliability's own 95% bootstrap interval,
  resampling tasks the same way `ci95` does — reported because correcting
  `rho` by a noisily estimated reliability widens the corrected interval,
  and `rho_corrected` alone would overclaim precision it doesn't have.
  `reliability_ci95` is `null` whenever `reliability` itself is `null`; the
  accompanying `reliability_ci95_n_skipped` (same meaning as `ci95_n_skipped`
  above) is present only alongside a real interval.

  **A reliability of exactly `0.0` is a real result, not a missing one.** It
  means the two halves came back anti-correlated — no shared signal — and it
  is reported as zero because a reliability is a variance ratio that cannot
  be negative. Expect it to show up occasionally in the bootstrap tail rather
  than in the point estimate; when it *is* the point estimate, the instrument
  found nothing and `rho_corrected` will be `null` rather than a large
  number.
- **`rho_corrected`** — `rho` divided by `sqrt(reliability)`, i.e. the
  attenuation-corrected estimate; `null` if `ceiling.reliability` is `null`
  or non-positive. This corrects for measurement error on our side only —
  AEI publishes no per-task *n*, so their sampling error can't be estimated.
  Correcting only our side gives rho_partial = rho_obs / sqrt(reliability_ours)
  = rho_true * sqrt(reliability_AEI), and since reliability_AEI ≤ 1,
  rho_partial ≤ rho_true: a partial correction and a **lower** bound on the
  true correlation, not an upper one, and not a clean disattenuation.
- **`turn_count_profile`** — the confound check (§9.4): augmentation share
  within each turn-count bucket (`1`, `2-3`, `4-10`, `11+`), with counts
  alongside rates. If share tracks turn count closely, a high rho is partly
  evidence about conversation length rather than collaboration pattern.
  H2's frame is shallower than H1's on this axis (1.61 mean turns against
  2.2), so the `11+` bucket is thin exactly where `Task Iteration` and
  `Feedback Loop` live — read counts, not just the rate.
- **`level_differences`** — the applied result (§9.5): median absolute and
  90th-percentile per-task gap in percentage points between our share and
  AEI's, plus the signed mean. Reported apart from `rho` on purpose — H2 is
  a claim about ordering, so a large level gap next to a high rho is a
  coherent, reportable result, not a contradiction to resolve.
- **`comparator`** — the exact AEI slice used (release file, source,
  period, geography, hierarchy level, metric), so the result is
  self-describing without cross-referencing `h2.aei`.

**The k=50 nested sensitivity is free** — it's a prefix of the same file:

```bash
uv run h2-analyze \
    --labels out/h2_labels__openrouter-openai-gpt-5.6-luna__ee587f1ca019.jsonl \
    --quota 50 \
    --out out/h2_results_k50.json
```

Worth knowing before reading it: `--quota 50` does not filter down to a
depth-50 subset — `task_shares` only truncates by `task_rank`, so a task with
fewer than 50 candidates simply contributes what it has (its own
`n_bucketed` will show that). Expect `n_tasks` close to 491 here, not a
smaller depth-≥-50 subset; check `per_task[...]["n_bucketed"]` against 50 for
tasks you want the literal depth-50 comparison for. Depth is therefore uneven
across tasks in this arm, unlike the equal-quota primary — the design doc's
§9.3 (amended 2026-08-10, before any draw or label existed) describes this
estimator directly, so there is no discrepancy left to reconcile here.

## What must never happen

**Do not import H2 labels into `out/ratings.sqlite`.** The importer refuses
them by design. `_check_draw` in `src/h1/import_labels.py` (lines 156–170)
compares the label file header's `draw_sha256` against the store's
`run_config['sample_sha256']`:

```python
if row[0] != header["draw_sha256"]:
    raise ValueError(
        f"{path}: the run was made against draw {header['draw_sha256'][:12]}… "
        f"but this store holds {row[0][:12]}…. Labels for conversations that "
        "are not in this database are unjoinable, not merely incomparable."
    )
```

`out/ratings.sqlite`'s `run_config['sample_sha256']` is H1's draw hash, not
H2's, so this check always fails for an H2 label file and the import raises
before writing anything. **That refusal is correct, not a limitation to
work around.** The store belongs to H1's draw; `classifier_labels.sample_id`
has no foreign key into `samples` (`_check_sample_ids`'s own docstring
explains why the check exists at that grain too), so a second study's
`sample_id`s sharing one store would either fail to join — the label
`import_labels.py` is designed to prevent — or, if two draws ever produced a
colliding `sample_id`, join silently to the wrong conversation. One store
holding two studies' draws makes every `(sample_id, run_id)` join
ambiguous. H2's analysis reads label files and the draw file directly and
was designed that way for exactly this reason — no SQLite step exists to
skip.

**Do not run the real H2 judge run with `--no-verify-hash`.** It removes the
draw-hash guard rather than redirecting it to H2's hash; `--expect-sha256
<draw sha256>` is the only correct way to run the pinned draw through
`h1-classify`.

**There is no resume.** Repeated from above because it matters most here: a
run that dies partway is re-run from scratch to a new output path, at full
cost and full time, not resumed from where it stopped.

**Do not edit the prompt asset**
(`src/h1/prompts/aei_collaboration_pattern.txt`). `prompt_version` is
derived from its contents specifically so a change is detectable; editing it
mid-study silently invalidates comparability between judges and between this
run and H1's.

**Do not change the floor after seeing rho.** Floor 25 / cap 50 is a
pre-registration decision, fixed in the design doc before any label existed,
trading task count against per-task depth (§6.1: 491 tasks at k=25 gives a
tighter corrected CI than 352 tasks at k=50 despite worse per-task noise).
Revising it once results are visible is the same model-shopping the
classifier runbook warns against for judge selection — choosing the
analysis that produces the more favourable number after seeing the data.

**Do not silently accept a materially different task or conversation
count.** ~491 tasks and ~22,441 conversations is the expected shape (see
above); a different number on a re-draw means the frame or the AEI slice
moved and needs to be understood, not treated as this run's new baseline.
