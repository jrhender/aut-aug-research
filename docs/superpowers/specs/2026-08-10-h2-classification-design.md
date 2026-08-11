# H2 Classification Run — Design

**Date:** 2026-08-10
**Status:** Draft, awaiting review
**Scope:** The task-level draw, the classifier run, and the analysis that tests H2.

## 1. Context

H2 of the research proposal claims:

> **H2 (task-invariance).** Per-task augmentation share rank-correlates across two
> dissimilar corpora. This is a claim about ordering only; levels are expected to
> differ and are reported separately.

The proposal names three anchors. Two are borrowed from AEI's own published
aggregates and were measured in `h2_task_autaug_dispersion.ipynb`:

- **ρ ≈ 0.91** — month-to-month stability within `claude_ai`; the pipeline's
  ceiling when the task is held fixed.
- **ρ ≈ 0.58** — `claude_ai` against `1p_api`; same classifier, period and
  vendor, differing only in population.

The third is measured inside this study rather than borrowed: the **split-half
ceiling** of our own sample, which bounds how much of any observed gap is
instrument noise rather than a real difference between corpora.

The test is asymmetric. A high ρ is strong evidence for task-invariance; a low ρ
is a bound, not a verdict, because task-differential composition (§11) can
depress it without the underlying claim being false.

### 1.1 What already exists

This spec inherits a working instrument. Nothing here re-opens it.

- **The classifier runs.** `h1-classify` (`src/h1/classifier/`) is built, tested,
  and has completed two full runs over the H1 draw with zero parse errors.
- **The instrument is frozen.** `prompt_version` `ee587f1ca019`,
  `renderer_version` `1.0.0`, `temperature` 0.0. Editing the prompt asset between
  runs would make a model difference and an instrument difference
  indistinguishable (classifier spec §8.6).
- **The judge is pre-registered.** `openrouter/openai/gpt-5.6-luna` is H2's
  judge; `gpt-5.6-terra` is the sensitivity check.

  **Amended 2026-08-11 — the judge was `gpt-5.6-luna-pro` until this date.**
  The original choice was taken on judge-vs-judge evidence alone (luna-pro
  against terra: raw agreement 93.2%, Cohen's κ 0.876), which needed no rater
  time and spent no pre-registration. The switch to `luna` is a cost decision:
  a luna-pro run measured $0.00134/sample against the dashboard, putting the
  full draw near $30, and `luna` bills materially less for the same prompts on
  an identical rate card ($0.10/$0.60 per 1M for both).

  **Why this is not model shopping.** No H2 outcome existed when the switch was
  made — no per-task share, no ρ, no ceiling had been computed on any judge's
  labels. What had been seen was a parse-error rate (0/8,373, luna-pro) and a
  20-sample label comparison, neither of which is the quantity H2 tests. The
  decision is recorded here, before any H2 statistic is produced, so it can be
  audited against that claim.

  **What the switch costs, and how it is repaid.** H1's adequacy evidence — the
  reason the classifier may be pointed at non-Claude transcripts at all — was
  established against luna-pro (`reveal_run_id` `XJD4hcudThF7XaRDExMiAj`, rated
  by `alice`). It does not transfer to `luna`. **H1 is therefore being re-run
  against `luna`**, restoring the chain rather than spending it, and H2's
  results must be read against that re-run rather than against the original.
  A 20-sample comparison of the two judges agreed on 17/20, with two of the
  three disagreements crossing the automation/augmentation boundary — thin
  evidence, but pointed at exactly the axis H2 measures, which is a further
  reason the re-run matters.
- **The backend is pinned.** `provider={"order":["OpenAI"],"allow_fallbacks":false}`.
  `allow_fallbacks: false` is the load-bearing half; an `order` preference alone
  is a hint, not a pin.

### 1.2 What H1 does not provide

The H1 draw is stratified by **GWA**, 8 conversations per stratum across 37
strata. At task level that is one or two conversations per task — unusable for a
per-task share. H2 needs its own draw. Nothing from `out/sample.jsonl` carries
over except the instrument and the frame-building rules.

## 2. Scope

**In scope**

- A task-stratified sampler over the OEI corpus, producing a frozen, hashable draw.
- One classifier run over that draw on the pre-registered judge.
- A sensitivity run on a subsample against the second judge.
- The per-task augmentation share, the Spearman test, the split-half ceiling, and
  the turn-count confound check.

**Out of scope**

- Re-deriving the OEI → O\*NET mapping. The released mapping is used as-is.
- Any change to the classifier, prompt asset, or renderer.
- Human rating of the H2 draw. H2 rests on H1's transfer evidence, not on new
  human labels.
- The `1p_api` source as a primary comparator (§4).

## 3. Architecture

Files, not imports, exactly as H1:

```
OEI parquet ──▶ [h2.sampler] ──▶ h2_sample.jsonl ──▶ [h1-classify] ──▶ h2_labels.jsonl ──┐
                                                                                          │
AEI claude_ai CSV ────────────────────────────────────────────────────────▶ [h2.analysis] ┘
                                                                                 │
                                                                                 ▼
                                                                          h2_results.json
```

`h2.sampler` is a **new module** that imports `build_rows`,
`dedupe_by_conversation_hash`, `build_frame`, and `project_conversation` from
`h1.sampler` rather than editing it. `h1.sampler` is load-bearing
pre-registration code whose behaviour is attested by a published SHA-256; its
stratum and quota are module constants (`sampler.py:17-18`). Generalising it in
place would put a completed phase's provenance at risk to save one file.

**H2 labels are never imported into `out/ratings.sqlite`**, and the existing
importer already enforces this rather than merely discouraging it:
`import_labels.py:159-167` refuses any label file whose header `draw_sha256`
differs from the store's `run_config['sample_sha256']`. H2's draw has a
different hash by construction, so an attempted import fails loudly. That is the
guard working — the rating store belongs to H1's draw, and a store holding two
studies' draws would make every `(sample_id, run_id)` join ambiguous. H2's
analysis therefore reads label JSONL and the AEI CSV directly, and needs no
database.

**Existing tooling that H2 reuses unchanged.** `scripts/compare_judges.py`
already operates on label JSONL plus the draw file rather than on SQLite — its
`load()`, `turn_counts()`, `bucket_of()` and `BUCKETS` need no adaptation. It
covers the second-judge sensitivity (§9.3) outright, and its turn-count buckets
are the ones §9.4 should use, so the confound profile lines up with the
parse-error profile in `h1.classifier.report` instead of inventing a second
bucketing.

`h1.analysis` is **not** reused: it computes per-conversation label agreement
(Cohen's κ between label sources) against the SQLite store, whereas H2's unit is
the task and its statistic is a rank correlation between aggregate shares.
Different unit, different statistic, different source.

## 4. The comparator, pre-registered

Fixed before any labels exist:

| | |
| --- | --- |
| Release | AEI sixth release, `aei_claude_ai_2026-06-26.csv` |
| Source | `claude_ai` (not `1p_api`) |
| Period | `date_start == 2026-05-01` |
| Geography | `geo_level == global` |
| Hierarchy | `hierarchy_level == 0` (O\*NET Task) |
| Metric | `collaboration_bucket_augmentation_pct` |
| Tasks published | **2,691** |

`1p_api` is excluded as primary comparator on measured grounds, not preference:
its automation share is ceiling-compressed (71% of tasks in the 90–100 band, 12%
tied at exactly 100.00), and its month-to-month rank stability is visibly weaker
(ρ ≈ 0.81 vs 0.91) as a direct consequence. It is reported as a secondary
comparison only, with that limitation stated.

The AEI release must be pre-registered because their task split has moved
between releases.

## 5. The sampling frame

Built by the same rules as H1, verified to reproduce H1's figures exactly.

1. **Two-pass I/O.** Pass 1 reads only the cheap frame columns; pass 2 fetches
   `conversation` for selected rows only. `conversation` is ~97% of the corpus
   on disk.
2. **Primary task = `matched_tasks_filtered[0]`.** Rows with no matched task, or
   a null `task_id`, are dropped and counted in `frame_stats`, never hidden.
3. **Global dedupe by `conversation_hash`**, first occurrence in input order, run
   once over the fully assembled frame — not per shard, because duplicates span
   shards. H1's first draw was discarded over exactly this: 133,220 duplicate
   rows, 16.6% of the frame, giving repeated conversations elevated selection
   probability.

**No O\*NET crosswalk is needed.** OEI's `task_id` and AEI's `node_external_id`
are the same O\*NET Task ID space and join directly. The crosswalk
(`h1.onet`) is required only for H1's GWA stratification.

### 5.1 Measured frame (probe, 2026-08-10)

| | |
| --- | --- |
| Corpus rows | 1,674,316 |
| Distinct conversations after dedupe | 1,437,035 |
| Mapped to a primary task | 668,365 *(reproduces `h1.sampler` exactly)* |
| Distinct primary tasks in OEI | 7,694 |
| **Tasks also published by AEI** | **1,732** |
| Conversations in those tasks | 358,072 |

Depth is the binding constraint, not overlap:

| Minimum depth | Tasks qualifying |
| --- | --- |
| 10 | 768 |
| **25** | **491** |
| 50 | 352 |
| 100 | 247 |
| 200 | 170 |

## 6. The draw

**Floor 25, cap 50.** Every task with ≥ 25 eligible conversations is included;
each contributes `min(depth, 50)`.

| | |
| --- | --- |
| Tasks | **491** |
| Conversations to classify | **22,441** |
| Estimated input tokens | ~83M |
| Estimated cost | **~$9** at $0.10/$0.60 per 1M |
| Estimated runtime | ~1 hour |

### 6.1 Why floor 25, and why cap 50

The floor and the cap are separate purchases and were judged separately.

**The floor buys task count, which is not recoverable.** SE(ρ) ≈ 1/√(n−1), so
491 tasks give 0.045 against 352 tasks' 0.053. Dropping the floor from 50 to 25
costs ~$2.

**The cap buys only a reduction in attenuation, which is correctable.** Per-task
share SE ≈ 50/√k pp against a between-task SD of 19.9pp. Raising the cap from 50
to 200 costs ~$14 and moves attenuation from 0.935 to 0.957, with **no** change
to SE(ρ). Attenuation is a bias the split-half ceiling (§9.2) exists to correct;
task count is irrecoverable. At an illustrative true ρ = 0.70, 491 tasks at k=25
give a corrected 95% CI of [0.601, 0.799] against 352 tasks at k=50 giving
[0.589, 0.811] — more tasks at shallower depth wins.

The floor is a **pre-registration decision**. It fixes both the task count and
the worst-case per-task SE (10.0pp at depth 25). Choosing it after seeing ρ is
the model-shopping the classifier runbook warns about.

### 6.2 Departures from `h1.sampler`, and why

**Stratum is `task_id`, not GWA.** Forced by the hypothesis.

**Per-task RNG seeding.** `random.Random(f"{seed}:{task_id}")` per task, rather
than H1's single shared `random.Random(seed)` walked over sorted strata
(`sampler.py:46`). Under a shared RNG, each stratum's shuffle depends on how many
strata were shuffled before it, so revising the floor reshuffles every task and
invalidates the draw. Per-task seeding makes each task's ordering independent and
stable, which is what makes the nesting in §9.1 hold.

**Round-robin by within-task rank is retained**, and does more work here than in
H1. H1 round-robins so a *rater* stopping partway still holds a balanced sample
(`sampler.py:53`). With no human in H2's loop, it instead makes the nested-k
analyses literal prefixes of the file, and leaves a task-balanced partial log if
a run dies — and there is no resume.

**No backfill**, unchanged from H1. A task short of the cap contributes what it
has and is never topped up from another task.

### 6.3 Retained from `h1.sampler` without change

`sample_id = sha256(conversation_hash:seed)[:16]`; a header recording seed,
floor, cap, sampler version, OEI snapshot path, draw timestamp, `frame_stats`,
`realized_allocation`, `n_selected` and `n_tasks`; and `write_sample`'s refusal
to clobber an existing draw. The file's SHA-256 is the pre-registration anchor,
checked downstream exactly as `run_config['sample_sha256']` is for H1.

`toxic` and `redacted` are carried as covariates, not filters, as in H1.

## 7. The classification run

```bash
uv run h1-classify \
    --sample out/h2_sample.jsonl \
    --out out/h2_labels__openrouter-openai-gpt-5.6-luna__ee587f1ca019.jsonl \
    --model openrouter/openai/gpt-5.6-luna \
    --model-arg 'provider={"order":["OpenAI"],"allow_fallbacks":false}'
```

The existing runbook (`docs/superpowers/notes/classifier-runbook.md`) governs,
including its three non-zero-exit conditions and the rule that a run exiting
non-zero is never imported. Note that `order` names the *upstream*, so a pin is
vendor-specific: the runbook's `{"order":["OpenAI"],...}` is the correct value
for an `openai/gpt-5.6-*` judge, and copying an `["Anthropic"]` example across
would pin nothing and merely leave `allow_fallbacks: false` to fail the run.

Three things scale differently at 22,441 samples than at 296:

- **Throughput.** The H1 runs completed 296 samples in 46s and 33s. Linear
  extrapolation gives ~1 hour, but rate limits will bite well before 22,441 and
  the figure should be treated as a floor, not an estimate.
- **There is no resume.** A run that dies is re-run from scratch to a new output
  path. At H1 scale that cost seconds; here it costs an hour and ~$9.
- **Cost accounting is unreliable.** OpenRouter's token counts in the `.eval` are
  known-bad (terra reported 3 input tokens for a 192,950-character prompt). Read
  real cost from the dashboard.

**Sensitivity judge.** `gpt-5.6-terra` on a pre-registered subsample: the
rank-0 conversation of every task, i.e. 491 conversations. This is a nested
prefix by construction (§6.2), needs no second draw, and is fixed now rather
than chosen after seeing the primary judge's labels. Note terra bills
$1.00/$6.00 per 1M against luna's $0.10/$0.60, so 491 conversations cost
roughly $7, not the ~$0.20 an earlier draft assumed.

## 8. The statistic

**Per-task augmentation share**, defined to match AEI's construction exactly.
Verified against all 2,691 published tasks: AEI's six pattern percentages sum to
100 (max deviation 0.020), its two buckets sum to 100 (max deviation 0.010), and

> automation = (directive + feedback_loop) ÷ (100 − none) × 100

reproduces the published `collaboration_bucket_automation_pct` with a mean
residual of 0.000 and a maximum absolute residual of 0.077.

So:

- **Automation** = Directive, Feedback Loop
- **Augmentation** = Task Iteration, Learning, Validation
- **`None` is excluded from the denominator**, not from the data.

This resolves the tension with importer rule 4. `None` labels are stored and
reported — dropping them at import would restrict the data to the classifier's
confident cases — but the *bucket share* excludes them by construction, because
that is what the comparator does. The `None` rate is reported per task as a
data-quality covariate; a task whose `None` rate is extreme has a share computed
on a thin denominator, and §9.4 tests whether that drives anything.

`parse_error` rows are excluded and reported separately. They shrink a task's
effective denominator below its quota, so per-task effective *n* is recorded, not
assumed equal to k.

## 9. Analysis

### 9.1 Primary test

**Spearman ρ between per-task augmentation share (WildChat/OEI, this study) and
`collaboration_bucket_augmentation_pct` (AEI `claude_ai`, May 2026), over the
491 tasks, at equal quota k = 25.**

Equal quota is the primary estimator even though up to 50 conversations are
drawn per task. Equal depth gives homoskedastic measurement error, which is what
makes the split-half ceiling well-defined and the attenuation correction clean.
Because the draw round-robins by within-task rank, the k=25 analysis is a literal
prefix of the file.

Reported with a bootstrap CI over tasks, alongside the attenuation-corrected
estimate and the ceiling that corrects it.

### 9.2 The split-half ceiling

Split each task's 25 conversations into halves of 12 and 13 by draw rank,
compute the share in each half, and correlate the two across tasks. Spearman-Brown
steps the result up from half-depth to full depth. This estimates how much of
any observed gap from 0.91 is our own instrument noise, and is the reliability
used for attenuation correction.

Reported with its own uncertainty. Correcting ρ by a noisily estimated
reliability widens the corrected interval, and quoting a corrected ρ without that
is overclaiming.

### 9.3 Nested sensitivities

All are prefixes of the same draw and cost nothing extra:

- **Quota 50, applied per task** (`h2-analyze --quota 50`) — the same
  equal-quota estimator as the primary, with the depth raised from 25 to 50.
  `task_shares` filters each task's records to `task_rank < 50`; it does not
  drop tasks whose natural depth is shallower than 50. All ~491 tasks are
  therefore retained, each contributing at `min(depth, 50)`, not only the
  ~352 tasks with depth ≥ 50. Depth is consequently uneven across tasks —
  the ~352 at depth 50 alongside others as shallow as the floor of 25 — so
  this arm has **heteroskedastic measurement error**, unlike the
  homoskedastic primary (§9.1) that equal quota was chosen to give. It still
  trades some tasks' effective depth for others' and should move ρ within CI
  if the floor choice is not driving the result; it is a looser sensitivity
  than a true depth-50 subset would be, not a substitute for one.
- **Second judge** on the 491 rank-0 conversations (§7). Needs no new code —
  `scripts/compare_judges.py` takes two label files and the draw, and already
  reports raw agreement, Cohen's κ, marginals, and disagreement by turn-count
  bucket.
- **`1p_api` as comparator**, with its ceiling-compression caveat (§4).
- **Concordance subset** — tasks where OEI's and AEI's mappings agree most
  strongly, per the proposal's mapping-divergence sensitivity.

### 9.4 The turn-count confound

The proposal flags this explicitly: *"check whether turn count alone recovers the
label; if so then a high ρ may be a classifier artefact."* Built in from the
start, not bolted on.

Regress the label on turn count alone and report how much of the per-task share
it recovers. If turn count predicts the label nearly as well as the classifier
does, a high ρ is evidence about conversation length rather than about
collaboration pattern. H1's judge-vs-judge data already hints at the mechanism:
disagreement runs 4.8% at 1 turn and 0/10 at 11+, so the long tail is where the
judges agree perfectly and where `Task Iteration` and `Feedback Loop` live.

Use the turn-count buckets already defined in `scripts/compare_judges.py`
(`1`, `2-3`, `4-10`, `11+`), which match `h1.classifier.report`. A second
bucketing invented here would make the confound profile incomparable to the
parse-error and disagreement profiles it needs to be read beside.

Note the H2 frame is shallower than H1's on this axis — 1.61 mean turns across
the overlap frame against 2.2 in the H1 draw — so the `11+` bucket will be
proportionally thinner, and the confound check has correspondingly less
resolution exactly where the interesting labels live. Report bucket counts, not
just rates.

### 9.5 Applied result

Per-task differences in percentage points between WildChat and AEI aggregates —
median absolute and 90th percentile — reported separately from ρ. H2 is a claim
about ordering; levels are expected to differ and a large level gap alongside a
high ρ is a coherent, reportable result.

## 10. Pre-registration commitments

Fixed before the first label exists, all of them already fixed by this document:

1. Comparator release, source, period, geography, hierarchy level, metric (§4).
2. Floor 25, cap 50, seed, and the primary quota k = 25 (§6).
3. Judge model, backend pin, and the sensitivity judge and its subsample (§1.1, §7).
4. Bucket mapping and `None` handling (§8).
5. Primary test, ceiling method, and the sensitivity list (§9).

The draw file's SHA-256 anchors 2. The instrument's `prompt_version` and
`renderer_version` anchor 3.

## 11. Risks and limitations

**Selection on WildChat popularity.** 491 of AEI's 2,691 published tasks, chosen
by having ≥ 25 conversations in OEI. This is selection on the frame, not on the
outcome, so ρ is not biased by it — but it restricts range and must be reported
as a denominator, not elided. The excluded 2,200 tasks are systematically the
ones WildChat users do not bring to a chatbot.

**Rank is only partly confound-resistant.** Spearman survives a uniform shift but
not task-differential composition: a WildChat translation chat may be a hobbyist
where the Claude equivalent is a professional. This is the proposal's own stated
limitation and no design here removes it.

**Mapping divergence.** AEI maps via clustering and tree search, OEI via
embedding retrieval plus an LLM filter, so mode divergence is partly entangled
with divergence in task representation. §9.3's concordance subset is the
sensitivity, not a fix.

**Single-judge labels, no human ceiling on this draw.** H1 ships single-rater
(`h1-implementation-decisions.md` §7), so a judge-rater disagreement cannot be
attributed to model error rather than ordinary labelling variance. H2 inherits
that limit.

**A null is the likelier outcome**, per the proposal — WildChat is
creative-skewed and occupational relevance is an LLM judgement. It is also the
sharper result.

**OpenRouter provenance.** `model_id` records the slug requested, not the backend
that served each sample. The pin (§1.1) is what makes the run attributable; the
resolved args are written into the run header so the pin is provable after the
fact.

## 12. Open questions

- **AEI's own per-task sampling error is unknown.** The attenuation analysis
  treats the comparator as measured without error. AEI publishes no per-task *n*,
  so their side's contribution to attenuation cannot be estimated, and the
  ceiling in §9.2 bounds our instrument only. This should be stated in the
  writeup rather than silently assumed away.
- **Whether `h2.sampler` should re-verify the frame** on every run, or read a
  cached frame manifest. The frame pass is ~5 minutes over 17GB; re-deriving it
  is safer, caching it is faster. Recommend re-deriving, and recording
  `frame_stats` in the header so a drift is visible.

## 13. Amendments

**2026-08-10 — §9.3's k=50 sensitivity bullet rewritten to describe the
estimator the code actually runs.** The original text promised "k = 50 over
the 352 tasks with depth ≥ 50" — a filtered subset. `--quota 50` does not
filter tasks; `task_shares` truncates each task's records to `task_rank <
quota` and keeps every task that has any records at all, so a task shallower
than 50 contributes at its natural depth rather than being dropped. Running
`--quota 50` therefore gives ~491 tasks at uneven depth, not 352 tasks at a
uniform depth of 50. The bullet now says that.

This is legitimate to fix by amending the spec, not by adding a
depth-filtering flag, because of when it happened: made on 2026-08-10, before
`h2-draw` had produced a draw and before any label existed, so no result was
in view to shop against. It corrects a description of an estimator to match
the code that implements it — not a revision of an analysis after seeing
where the data landed. Had a draw or labels already existed, the correct fix
would have been the flag, not the words, to avoid the appearance of choosing
the estimator that reads better after the fact.
