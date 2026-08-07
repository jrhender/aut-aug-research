# Inspect Classifier Run — Design

**Date:** 2026-08-05
**Revised:** 2026-08-06, against the implemented harness on `h1-rating-harness`
**Revised:** 2026-08-06, for multiple judge models (section 8.3, section 6.3)
**Status:** Approved, ready for implementation planning
**Scope:** The AEI collaboration-pattern classifier run, built on UK AISI Inspect.

## 1. Context

This spec implements §7 ("Deferred: classifier run") of
[`2026-08-05-h1-human-rating-harness-design.md`](2026-08-05-h1-human-rating-harness-design.md),
which scopes it as:

> a small Inspect task — one sample per transcript, AEI prompt verbatim, a single model —
> writing to `classifier_labels`

Section references written as "§n" are to that spec ("the H1 spec"). References to this
document are written in full.

### 1.1 What now exists

The first draft of this spec was written when the harness was unbuilt. It is now
implemented on branch `h1-rating-harness`, and several assumptions here were wrong. What
the classifier run can now rely on:

| Artifact | State |
| :-- | :-- |
| `out/sample.jsonl` | **Exists**, tracked in git. 296 samples, 37 GWAs at full quota, seed 20260805 |
| Draw SHA-256 | `bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9` |
| `classifier_labels` table | **Exists** in `src/h1/db.py`, exactly the §5.7 columns |
| `src/h1/labels.py` | **Exists** — the canonical label vocabulary |
| Blind phase | Implemented and exercised |
| Reveal phase | **Not built**; gated on this work |

Realized *n* is **296, not the spec's ~320**: the O\*NET crosswalk yields 37 GWAs rather
than the assumed ~40. No stratum fell short of the 8-per-GWA quota.

The classifier labels are needed by two consumers:

- **Phase 2 of the rating harness** (§5.2, reveal), which cannot run until this exists.
  Section 8 of this document covers that interaction in detail.
- **The classifier-versus-human comparison** (§6.3), which reports agreement against each
  rater separately.

Neither is built here.

### 1.2 Correction to the H1 spec, §1.3

The H1 spec states that the paper's prompt has five labels, that the sixth release's
`collaboration_none_pct` implies a taxonomy that "has since grown a sixth label, `none`",
and that the six-label choice is a divergence requiring pre-registration disclosure.

The prompt text (Appendix A) shows this is not the case. The prompt defines five
collaboration *patterns* and separately, explicitly, permits `None` as an answer:

> If you are unsure or there is not enough context to determine the most representative
> pattern, return 'None' as your answer. Use 'None' liberally---for only some
> conversations will this task be possible.

`None` was available from the paper's own prompt. Consequences:

- There is no taxonomy divergence to declare in the pre-registration. **H1 spec §1.3 still
  states otherwise and should be corrected before pre-registration.**
- The rater label set and the classifier label set are natively identical, so §5.2's
  confusion matrix is square with no special-casing.
- `none` is a substantive label carrying "the task was not possible here", not a residual
  bucket.

The implementation has already adopted the corrected reading ahead of the spec text:
`src/h1/labels.py` defines `NONE` as a peer of the five patterns, `app.py` shows raters the
`None` guidance quoted above, and `agreement_report` reports `None` separately from the
automation/augmentation binary. Only the H1 spec's own §1.3 and §5.3 wording is now stale.

### 1.3 What the classifier sees

Per §1.2 of the H1 spec and confirmed by the prompt text: the transcript and nothing else.
No O\*NET task assignment, no conversation summary. This design introduces no additional
context, so the rater/classifier information symmetry is preserved.

## 2. Scope

**In scope**

- The verbatim AEI collaboration-pattern prompt, stored as a content-addressed asset and
  established as the single source of that text.
- An Inspect task: dataset loader, solver, answer-parsing scorer.
- `classifier_labels.jsonl` output on the §5.7 column schema.
- Loud, separable reporting of parse failures.

**Out of scope**

- Agreement scoring of classifier versus human (§6.2, §6.3) — that lives in the H1 spec's
  export and analysis component, operates over the ratings database, and deliberately uses
  no adjudicated gold standard. An Inspect scorer compares against a single `target` and is
  the wrong shape for it.
- The importer that loads this output into `ratings.sqlite`, and the reveal-phase UI.
  Section 8 specifies what they need from this component; building them is separate work.
- H2 comparison against AEI per-task aggregates.
- **The judge-versus-judge analysis itself.** Multiple judge models are now a supported and
  designed-for case — section 8.3 gives the storage model and section 6.3 the file layout —
  but no comparison run is specified here, no model list is chosen, and the analysis code
  that consumes several runs belongs to the H1 spec's export component.

## 3. Architecture

```
out/sample.jsonl ──▶ [inspect task] ──┬──▶ logs/*.eval          (full provenance)
 (frozen draw,                        │
  SHA bcf3e812…)                      └──▶ classifier_labels.jsonl ──▶ [importer,
                                            (§5.7 schema)               not built here]
                                                                            │
                                                                            ▼
                                                                     ratings.sqlite
                                                                   classifier_labels
```

Consistent with §3 of the H1 spec, components are connected by files rather than imports —
with one deliberate exception, the label vocabulary (section 5.3).

**Input is `sample.jsonl`, not `inspect_dataset.jsonl`.** The latter carries a human
`target` this task has no use for, is emitted per-rater by `write_inspect_dataset`, and
cannot exist until rating is complete. Reading the frozen draw directly means the classifier
run is independent of rating progress.

**Output is JSONL, not a direct write to `ratings.sqlite`.** The table now exists, so this
is no longer about avoiding two owners of one schema; it is about the run being repeatable
and inspectable without touching a database that holds live judgments. The JSONL matches
the table's columns exactly, so the importer is a straight load.

### 3.1 Code location

The task lives in the existing `h1` package (`src/h1/`), not a standalone package.

The first draft assumed standalone. That is wrong now that `src/h1/labels.py` exists: the
label strings are the one thing that must not be duplicated (section 5.3), and a separate
package would either re-declare them or take a dependency on `h1` anyway. `inspect-ai`
becomes a dependency of the `h1` project.

## 4. Component: Prompt asset

The prompt lives at `src/h1/prompts/aei_collaboration_pattern.txt` as a data file, never as
a string literal in code. `prompt_version` — the §5.7 column — is the first 12 hex
characters of the file's SHA-256, so it is derived on read and cannot drift from the text
it names.

### 4.1 Fidelity decisions

Reproduced from Handa et al. 2025 Appendix F.3. Three transcription questions arose; all
are recorded because "verbatim" is only meaningful if the departures are enumerated.

| Item | Decision | Rationale |
| :-- | :-- | :-- |
| Stray `25` between the Validation definition and "Based on your analysis" | **Removed** | A page number captured by PDF text extraction, not prompt content. |
| `the one that is most appears most frequently` | **Kept** | A typo in the original. |
| `most representative of the user's response` | **Kept** | Odd phrasing in the original — the object is a conversation, not a response. |
| `Human:` / `Assistant:` framing | **Mapped to chat roles** | The prompt is completion-format. Everything between the markers becomes a single user message; the trailing `Assistant:` becomes the turn boundary. Recorded as a departure because it is one. |

The two typographical oddities are already pinned by tests in the harness, with an explicit
`DO NOT repair them` comment in `app.py`. Repairing either would be a silent paraphrase of
the instrument.

The asset file stores the prompt in full, including the `Human:` and `Assistant:` markers,
so it can be diffed against Appendix F.3 directly. Stripping them is the loader's job, and
`prompt_version` therefore hashes the text as published.

### 4.2 Single source of the prompt text

`src/h1/app.py` currently holds its own copies of the pattern definitions, the `None`
guidance, and three rating instructions, cited as copied from this document's Appendix A.
Adding the prompt asset creates a second home for the same words.

**The asset becomes the single source, and `app.py` derives its rater-facing text from
it.** This is not tidiness. The harness has already had one instrument-fidelity defect of
exactly this shape — three instructions reached the classifier and not the rater, and the
resulting disagreement would have been an artifact of the instrument rather than a finding.
Two independently maintained copies of the prompt reintroduce that failure mode, and it is
silent: nothing fails, the agreement number is simply wrong.

Until `app.py` is refactored, a test asserts the two copies agree byte-for-byte. That test
is the deliverable; the refactor can follow.

### 4.3 Conversation rendering

`{conversation}` is filled with the turn list rendered as `Human:` / `Assistant:` blocks
separated by blank lines. The paper's prompt establishes that convention in its own framing,
and the corpus has only `user` and `assistant` roles.

**Newlines within message content are preserved exactly.** The harness treats this as
load-bearing: rendering the rater's view with CommonMark's default single-newline collapsing
turned 36% of transcripts into run-ons, up to 405 lines of source code as one paragraph,
while the classifier received the raw newline-preserved string. That was fixed on the rater
side with `breaks: True`. The classifier side must not acquire the opposite defect.

This is a real degree of freedom the paper does not pin down, and a different serialization
is a different instrument. It is a pure, separately tested function, and `renderer_version`
is recorded in the run header (section 6.2).

## 5. Component: Inspect task

### 5.1 Dataset loader

`out/sample.jsonl` → Inspect `Sample`s. One sample per conversation.

The file's first line is a **header record** (`record_type: "header"`) carrying the seed,
frame statistics and realized allocation; subsequent lines are `record_type: "sample"`. The
loader skips the header and asserts the file's SHA-256 matches the expected draw.

- `input` — the rendered conversation, substituted into the prompt template.
- `id` — `sample_id`.
- `metadata` — `conversation_hash`, `gwa_id`, `gwa_name`, `n_turns`, `n_matched_tasks`,
  `primary_task_id`, `draw_order`, `shard`, `model`, `timestamp`, `toxic`, `redacted`.

Metadata is carried so the `.eval` log alone supports the covariate checks the research
proposal plans — in particular whether turn count alone recovers the label, which the
proposal names as the test of whether a high correlation is a classifier artefact.

**The run covers the full draw of 296.** The first draft proposed `--limit` over
`draw_order` for a nested pilot. Drop that: the harness pins `batch_size` for the life of a
database and `ensure_assignments` short-circuits for a rater who already has assignments, so
incremental extension is not implemented and all 296 are being rated as one batch. A partial
classifier run would only produce samples the reveal phase must then exclude. `draw_order`
nesting remains real at the sampling level and is still recorded.

### 5.2 Solver

Prompt template plus `generate()`. A single model, per §7. Model and temperature are task
parameters; whatever is resolved is recorded in the `.eval` log.

**Judges are reached through OpenRouter** (`openrouter/<vendor>/<model>`), so one key covers
a multi-model panel. The cost is to provenance: OpenRouter is a router, and `model_id`
records the slug requested, not the upstream that served each sample. It may route across
Anthropic-direct, Bedrock and Vertex, or — for open-weight models — across hosts at
differing quantizations, and it may fall back mid-run. So a run's `model_id` names the
*requested* model and the backend is unpinned, which is the section 8.6 confound one level
down: two runs stamped identically need not have been served identically. It bites hardest
for open-weight judges and least for `openrouter/anthropic/*`.

Inspect's provider accepts `models` and `provider` routing arguments that pin this, and
`--model-arg KEY=JSON` passes them through. `provider={"order":[...],"allow_fallbacks":
false}` is the pin that matters: an order preference alone still permits a mid-run reroute,
which is the failure being excluded. A pinned run fails where an unpinned one degrades
silently, which is the right way round for an instrument.

**The resolved model args are recorded in the run header.** Pinning a backend without
recording the pin leaves the run exactly as unattributable as an unpinned one, so the
constraint travels with the labels. Credential-shaped keys are redacted, because the header
is a shared artifact.

Pinned or not, the choice is made once for the whole panel: a run pinned to one upstream
against a run left to route freely is not a model comparison. An unpinned panel is legitimate
and must be declared as such in the writeup.

### 5.3 Answer parser, as a scorer

Parsing is a **scorer**, not solver-side post-processing, so labels land in the eval log's
score column and `inspect view` gives label distribution and per-label filtering without
extra tooling. The scorer records the label and asserts no correctness, because there is no
target — §6.3 compares against each rater separately, in the analysis component.

**Labels are recorded as the AEI strings verbatim, imported from `h1.labels`.** The first
draft specified snake_case normalization (`feedback_loop`). That is wrong.
`src/h1/labels.py` is explicit:

> These strings are the AEI collaboration-pattern classifier's own output values. Renaming
> any of them breaks comparability with AEI's published aggregates, so they are defined once
> here and imported everywhere.

The scorer therefore imports `PATTERNS`, `NONE` and `LABELS` rather than re-declaring them.
This is the one place a file boundary is deliberately not used: a duplicated vocabulary
that drifts produces a confusion matrix that silently fails to line up with the rater's.

Extraction: the content of `<answer>`, whitespace-trimmed, matched case-insensitively and
whitespace-insensitively against `LABELS`, then **recorded in `labels.py`'s canonical
casing**.

| Model output (any case/spacing) | Recorded label |
| :-- | :-- |
| `directive` | `Directive` |
| `feedback loop` | `Feedback Loop` |
| `task iteration` | `Task Iteration` |
| `learning` | `Learning` |
| `validation` | `Validation` |
| `none` | `None` |

Anything else — missing tags, prose outside the format, an out-of-vocabulary string,
multiple `<answer>` tags with differing content — is recorded as `parse_error`, never
coerced.

`parse_error` is deliberately **not** a member of `labels.LABELS`, so `labels.bucket()`
raises on it rather than silently bucketing an instrument failure.

The `<thinking>` block is captured verbatim into the output. It is per-sample rationale the
H1 spec did not plan for, and the most direct evidence available for §6.3's
systematic-versus-random question: a systematic `Feedback Loop`/`Task Iteration` leak biases
the automation/augmentation split, while scattered error is variance, and the two need
different downstream treatment.

## 6. Component: Output

### 6.1 Record schema

One object per sample. `sample_id`, `run_id` and `label` are the columns of the
`classifier_labels` table (section 8.3); `model_id` and `prompt_version` are carried
redundantly on every record and belong to the `classifier_runs` row; the remainder are
additive and ignored by the importer.

| field | in the database as | description |
| :-- | :-- | :-- |
| `sample_id` | `classifier_labels` (PK part) | joins to the harness `samples` table |
| `run_id` | `classifier_labels` (PK part) | Inspect eval run identifier; joins back to the `.eval` log |
| `label` | `classifier_labels` (NOT NULL) | one of the six AEI label strings, or `parse_error` |
| `model_id` | `classifier_runs` | as resolved by Inspect, not as requested |
| `prompt_version` | `classifier_runs` | SHA-256 prefix of the prompt asset |
| `thinking` | — | contents of `<thinking>`, or null |
| `raw_completion` | — | full model output, retained when `label` is `parse_error` |

`model_id` and `prompt_version` are run-level facts, so a record disagreeing with the header
means the file was edited or concatenated by hand. **The importer checks them against the
header and refuses the file on a mismatch** rather than picking a winner.

### 6.2 Run header

A header record — mirroring `sample.jsonl`'s own convention — carrying `model_id`, resolved
model parameters, `prompt_version`, `renderer_version`, `run_id`, the SHA-256 of the input
`sample.jsonl`, the `inspect_ai` version, this tool's version, and the UTC timestamp.

The `sample.jsonl` hash is load-bearing: it makes a label set attributable to a specific
frozen draw, which is the pre-registration property §3 of the H1 spec establishes. The
expected value is `bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9`.

The header is exactly the `classifier_runs` row (section 8.3). One header per file, and
section 9's ban on append and resume is what keeps that true.

### 6.3 One file per run, named for the run

A run writes one file and never appends, so N judge models means N files. The path carries
the two facts that distinguish them:

```
out/classifier_labels__<model-slug>__<prompt_version>.jsonl
out/classifier_labels__openrouter-anthropic-claude-sonnet-5__ee587f1ca019.jsonl
```

`<model-slug>` is `model_id` with `/` and `.` replaced by `-`. The convention is a
convenience, not a source of truth — the header inside the file is authoritative, and no
tool parses the filename. It exists because the alternative, seen in the first draft's
runbook, is N files called `classifier_labels.jsonl` in N directories, distinguished only by
a path a human chose while tired.

Two runs of the same model at different temperatures collide under this convention. That is
deliberate: put them in separate directories, because `model_params` is a header field and
the naming scheme is not the place to encode the full parameter space.

**Judge model selection is a pre-registration decision.** Which models are run, and how many,
is fixed before the labels are seen — the same reasoning section 8.3 applies to the reveal
run, one level up. Adding a judge after seeing that the existing ones disagree with the
raters, and reporting only the best-agreeing, is model shopping.

## 7. The `None` / `parse_error` invariant

**`None` and `parse_error` are separate values and must never be merged.** `None` is a
substantive judgment the prompt actively solicits. `parse_error` is an instrument failure.

This is the single most important correctness property here, because the failure mode is
silent. The sibling `augeval` project documents it from experience: a bad API key, an
unroutable model id, a schema-noncompliant model, and a genuinely ambiguous conversation all
landed in one `unclear` bucket, producing complete-looking runs whose every record was
`unclear` with no error raised.

Merging them here would be worse than a lost diagnostic. `None` is a published AEI metric
(`collaboration_none_pct`) and one of the six labels the raters can choose, so inflating it
with transport failures makes both the comparison against the sixth release and the
confusion matrix against the raters wrong rather than merely noisy.

Accordingly:

- The two are distinct values in the output vocabulary, and `parse_error` is outside
  `labels.LABELS`.
- The run reports `parse_error` rate on completion.
- A `parse_error` rate above a threshold exits non-zero. Default 5%, configurable. The
  threshold is a guard against believing a broken run, not a quality bar.
- Every `parse_error` record retains `raw_completion`, so diagnosis needs no re-run.

## 8. Interaction with the reveal phase

Phase 2 (§5.2) shows the rater the classifier's label and asks whether it is the best
categorization, replicating AEI's Appendix C protocol to yield a number comparable to 90.7%.
It is gated on `classifier_labels` being populated, and §8 of the H1 spec has the harness
refuse phase 2 for any sample lacking a row. This component is its only supplier, so seven
consequences belong here rather than being discovered during the reveal build.

### 8.1 `parse_error` rows are not imported

**The importer must skip `parse_error` records rather than writing them as labels.** The
table's `label` column is `NOT NULL` and the reveal screen renders whatever it finds;
importing a `parse_error` would ask a rater "is `parse_error` the best categorization of
this conversation?", which has no meaningful answer and would pollute the adequacy
statistic with instrument failures.

Skipping is the correct behaviour and composes with the existing gate: samples with no row
are refused for phase 2 automatically, with no special-casing.

The consequence must be reported, not silently absorbed. Those samples leave the phase-2
denominator, so the adequacy number is computed over 296 minus the parse failures, and the
writeup states both figures.

With several judges stored, the denominator is **per run**: each has its own parse-failure
set, so each has its own effective *n*. A judge-versus-judge comparison runs over the
intersection of the runs' successfully-parsed samples, and that intersection is smaller than
either run's own *n*. Report it explicitly — an agreement figure whose denominator is
silently the intersection of two failure patterns is not comparable to one computed over a
single run.

### 8.2 The parse-failure threshold is a power constraint, not just a diagnostic

Section 7's threshold reads as a sanity guard. Against the reveal phase it is also
statistical: every skipped sample shrinks the phase-2 sample.

§4.4 of the H1 spec puts the full draw's 95% interval at roughly ±3.4pp near 90% agreement.
At 296 samples the default 5% threshold permits ~15 losses before the run is rejected —
tolerable. A rate that passes the threshold but concentrates in one region of the corpus is
worse than its size suggests: the long multi-turn tail is where `Task Iteration` and
`Feedback Loop` concentrate, so length-correlated failures would preferentially delete the
augmentation-side labels.

**`parse_error` rate is therefore reported broken down by `n_turns` and `gwa_id`,** not just
as a scalar. A flat distribution is a nuisance; a concentrated one is a bias.

### 8.3 Many judges stored, one revealed

The harness schema as built holds one judge: `classifier_labels.sample_id` is a bare
`PRIMARY KEY`, so one label per sample and one classifier run per database. That forecloses
judge-versus-judge agreement, majority-vote or ensemble labels, and prompt-variant
comparison inside the database — every one of which is a question the corpus can answer for
the price of a second run.

**The schema gains a run dimension.** `run_id` joins the primary key, and the run's
provenance is normalized into its own table:

```sql
CREATE TABLE classifier_runs (
    run_id           TEXT PRIMARY KEY,
    model_id         TEXT NOT NULL,
    prompt_version   TEXT NOT NULL,
    renderer_version TEXT NOT NULL,
    draw_sha256      TEXT NOT NULL,
    model_params     TEXT,
    inspect_version  TEXT,
    h1_version       TEXT,
    imported_at      TEXT NOT NULL
);

CREATE TABLE classifier_labels (
    sample_id TEXT NOT NULL,
    run_id    TEXT NOT NULL REFERENCES classifier_runs(run_id),
    label     TEXT NOT NULL,
    PRIMARY KEY (sample_id, run_id)
);
```

`connect()` already sets `PRAGMA foreign_keys = ON`, so the reference is enforced: a label
cannot exist without the row recording which instrument produced it. That is the property
that makes several judges in one database analyzable rather than merely storable — a bare
`model_id` string on each label row would let two runs of the same model at different
prompt versions become indistinguishable.

This is a change to the H1 spec's §5.7 and to `src/h1/db.py`. It is cheap **only while no
`ratings.sqlite` exists**; once a rating sitting has been run it is a migration over live
judgments. Make it before rating begins.

#### The revealed run

Phase 2 shows the rater one label, so exactly one run backs a reveal sitting. Which one is
recorded as `reveal_run_id` in the existing `run_config` table, and **is immutable once
set** — the same treatment `load_sample` already gives `sample_sha256` and `batch_size`,
refusing a conflicting value rather than overwriting it.

**Which run backs the reveal is a pre-registration decision, fixed before rating begins.**
Choosing after seeing the labels would let the comparator be selected for a favourable
adequacy number, and storing several judges makes that temptation concrete in a way the
single-row schema did not: with five judges in the table, picking the reveal run afterwards
is a five-way garden of forking paths. The `run_config` immutability is the mechanism that
takes the choice off the table; making it a schema property rather than a discipline is the
point.

Phase 2 therefore reads `WHERE run_id = (SELECT value FROM run_config WHERE key =
'reveal_run_id')`, and the §8 gate — refuse phase 2 for any sample lacking a row — is
evaluated against that run alone. A sample the reveal run failed to parse is refused even if
four other judges labelled it.

#### Consequence for blinding

§5.5's server-side blinding is now a claim about *every* stored run, not one. A phase-1
response must leak no judge's label, and the existing test
(`test_blind_screen_never_leaks_the_classifier_label`) probes a single fixture label per
sample. **It must be extended to insert several runs and assert none of them reaches the
wire.** This is the one place where storing more judges enlarges an existing risk rather
than adding a new capability, and the blinding test is the only thing standing between a
live judgment set and contamination.

#### What the analysis gets

`agreement_report(conn, rater_a, rater_b, phase)` compares two raters. With a run dimension
the natural generalization is a *label source* — a `rater_id` or a `run_id` — which makes
rater-vs-rater, judge-vs-rater (§6.3) and judge-vs-judge the same function with different
arguments. Not built here; recorded so the export component does not grow three of them.

Judge-vs-judge needs no reveal phase and no human time, so it can run the moment two label
files exist.

### 8.4 Import after the blind phase, not during

Nothing in the schema prevents importing while blind rating is underway, and §5.5's
server-side blinding — the classifier label is never serialized into a phase-1 response — is
designed to make that safe and is directly tested.

**Import after the blind phase completes anyway.** The blinding test is the only thing
standing between a live judgment set and contamination, and there is no reason to spend that
guarantee for no gain. The classifier run itself can happen at any time; only the import
into `ratings.sqlite` needs ordering.

### 8.5 Two harness defects the reveal build must fix first

Neither is this component's work, but both block the consumer and are recorded so the
reveal build does not rediscover them:

- **`agreement_report` filters on a non-null `label`**, so it returns nothing for a
  reveal-phase call, which records `adequacy` and no label. Noted as known limitation 2 in
  `h1-implementation-decisions.md`.
- **No test exercises the `phase` dimension.** The schema, assignments, judgments and
  analysis all carry a `phase` column and the seams were verified by inspection, but phase 2
  is unexercised.

### 8.6 Two runs are comparable only if the instrument was identical

A model comparison is only a model comparison if everything except the model was held fixed.
Three header fields decide that, and all three are already recorded per run: `draw_sha256`,
`prompt_version`, `renderer_version`.

- **`draw_sha256` must match** the store's `run_config['sample_sha256']`. The importer
  rejects a run against a different draw outright — labels for conversations that are not in
  this database are not merely incomparable, they are unjoinable.
- **`prompt_version` and `renderer_version` differing is legal but must never be silent.**
  A prompt-variant comparison is a legitimate experiment; the failure mode is editing the
  prompt asset between run A and run B and then reading the difference as a model effect.

**Any analysis over two runs reports whether these agree, and a tool comparing runs that
differ on prompt or renderer version says so in its output rather than proceeding quietly.**
This is the multi-judge form of the fidelity defect section 4.2 describes: nothing fails, the
number is simply attributable to the wrong cause.

The comparison itself needs no database — two label files and `sample_id` are enough, and
the `.eval` logs hold the full prompt and completion per sample if a disagreement needs
reading. Storing runs in `ratings.sqlite` is for joining judges to *raters*; judge-vs-judge
is a file-level operation.

### 8.7 `None` labels are revealed, never filtered

Classifier `None` labels **are** revealed, not filtered. Asking whether `None` was the best
categorization is a meaningful question the prompt's own "use `None` liberally" instruction
invites, and dropping those items would restrict the adequacy statistic to the classifier's
confident cases and inflate it. AEI's Appendix C figure was computed over their framework's
actual labels, so filtering would break the comparison this phase exists to make.

## 9. Error handling

Mirroring §8 of the H1 spec — fail loudly, never drop silently.

- Refuses to overwrite an existing label file; a new run requires an explicit new output
  path. Same reasoning the H1 spec applies to `sample.jsonl`: the artifact is evidence. With
  several judges this is also what keeps run B from landing on run A's file — the naming
  convention in section 6.3 makes the collision unlikely, the refusal makes it harmless.
- **There is no append or resume.** A run either completes and writes one file, or it is
  re-run to a new path. Resume would mean a single label file spanning two model or prompt
  versions, and section 6.2 records those once per file. Inspect's own log retains
  partial-run state if a run dies, so nothing is lost by re-running.
- Fails if the input `sample.jsonl` SHA-256 does not match the expected draw.
- Reports `parse_error` rate, broken down per section 8.2, and exits non-zero above
  threshold.
- Transport failures surface as Inspect errors and are visible in the log; they are not
  caught and converted to a label.
- **A sample that reaches the log with no score is named and fails the run.** Found during
  implementation: a failed `generate()` — transport error, rate limit, context-window
  overflow — yields a sample with an empty `scores` dict, not a `parse_error`. Calling it
  one would put an instrument failure into the label vocabulary, which is section 7's
  argument applied to a second failure mode; dropping it quietly would let a run that lost
  samples look complete. It is counted, its `sample_id`s are printed, and any number of them
  exits non-zero.
- **A run that did not reach the whole draw is rejected.** Inspect abandons an eval once
  enough samples error, returning a short log and *no exception* — a 296-sample draw
  returning a 27-sample log was observed. The number of samples in the log is compared
  against the draw and a shortfall fails the run on its own, because section 5.1 has this
  component classify the full draw and a short label file is otherwise indistinguishable
  from a complete one.
- The shortfall and no-score messages print **before** the `parse_error` report, whose
  denominator counts only scored samples: on a badly failed run that report reads
  `0/0 (0.0%)`, which is reassuring and meaningless unless the reader already knows what is
  missing from it.

## 10. Testing

**Conversation rendering**

- Standard alternating turns; non-alternating and consecutive same-role turns.
- Empty turn list, single turn, unicode and embedded markup.
- **Newlines inside message content survive rendering** (section 4.3).
- Renderer output is stable across runs — it feeds a hash.

**Answer parsing**

- All six labels, including case and internal-whitespace variants, each recorded in
  `labels.py`'s canonical casing.
- Missing `<answer>` tags; prose wrapping the tags; multiple `<answer>` tags.
- Out-of-vocabulary label strings.
- `<thinking>` present, absent, and malformed.
- `None` and `parse_error` never collide — asserted directly, given section 7.
- Every recorded label is a member of `labels.LABELS`, or is exactly `parse_error`.

**Prompt asset**

- `prompt_version` is stable for unchanged content and changes when the file changes.
- The asset contains the documented departures (section 4.1) and no others.
- **The asset and `app.py`'s rater-facing copies agree byte-for-byte** (section 4.2).

**Dataset loader**

- The header record is skipped, not emitted as a sample.
- All 296 samples load; `sample_id` values are unique.
- A hash mismatch against the expected draw fails.

**Output**

- Records carry `sample_id`, `run_id` and `label`, plus the run-level `model_id` and
  `prompt_version`.
- Every record's `model_id` and `prompt_version` equal the header's (section 6.1).
- Overwrite refusal; input-hash mismatch detection.
- `parse_error` rate above threshold exits non-zero, and the per-`n_turns` and per-`gwa_id`
  breakdown is produced.

**Multiple runs** (section 8.3, section 8.6)

- Two runs over the same draw produce distinct `run_id`s and files that differ only where
  the labels differ.
- The header's `draw_sha256` is identical across runs of the same draw — this is what makes
  them joinable.
- Schema: two runs' labels for one `sample_id` coexist; the same `(sample_id, run_id)` twice
  is rejected by the primary key; a label whose `run_id` has no `classifier_runs` row is
  rejected by the foreign key.
- `run_config['reveal_run_id']` is immutable — a second, conflicting value raises rather
  than overwrites.
- **Blinding holds with several runs stored**: a phase-1 response leaks no label from any
  run (section 8.3). This extends the existing single-label test.

**End to end**

- A small fixture corpus through loader → solver → scorer → output, using Inspect's
  `mockllm`. No network in the test suite.

## 11. Dependencies and risks

- **`inspect-ai` is not yet a dependency** of the `h1` project and must be added to
  `pyproject.toml`.
- **The prompt is transcribed, not fetched.** It came from the paper rather than a
  machine-readable release, so a transcription error is possible in a way a checksum against
  an upstream artifact would rule out. Section 4.1 enumerates the known departures; an
  independent read of the asset against Appendix F.3 is worth doing once before the run that
  produces publishable labels. The harness's existing byte-for-byte tests pin the text
  against this document, which catches drift but not a shared original error.
- **Conversation serialization is unpinned by the paper** (section 4.3). A different
  rendering is a different instrument, and this is a plausible source of divergence from
  AEI's own results that no amount of prompt fidelity addresses.
- **The reveal phase has no test coverage of the `phase` dimension** (section 8.5). This
  component's output is its input, so a defect there surfaces as a classifier problem first.
- **§4.4's incremental-batch workflow does not exist.** The H1 spec claims rating can start
  at 100 and extend to the full draw "without invalidating earlier judgments". There is no
  working path: `batch_size` is pinned for the life of a database, and `ensure_assignments`
  short-circuits for a rater who already has assignments, so newly loaded samples are never
  shown. The `draw_order` nesting property remains real at the *sampling* level.
  **Mitigated** by rating all 296 in one batch, which is also why this component classifies
  the full draw rather than a prefix (section 5.1). Recorded in
  `h1-implementation-decisions.md`, known limitation 1, and belongs in the writeup's
  limitations section.
- **`agreement_report` would return nothing for a reveal-phase call.** It filters on a
  non-null `label`, and phase 2 records `adequacy` with no label. Nothing fails; the report
  is simply empty. **Fix this when phase 2 is built rather than discovering it then** — the
  failure is silent, and the natural time to notice is after a rating sitting has already
  been spent. Recorded in `h1-implementation-decisions.md`, known limitation 2, and repeated
  in section 8.5 because it blocks this component's only consumer.
- **Cost and runtime are unestimated, and multiply by the number of judges.** 296
  conversations with a `<thinking>` block each, against a frontier model, on a corpus whose
  turn counts run to 294. Inspect parallelizes, but a context-window overflow on the long
  tail would land as `parse_error` and be length-correlated, which is exactly the
  concentrated failure section 8.2 warns about. Estimate the cost of one run before
  committing to a panel of five.

  **Correction, from implementation:** an overflow does *not* land as `parse_error`. The
  generate call fails, so the sample reaches the log with no score at all, and section 9's
  no-score guard is what catches it. The length correlation still matters and the concern
  stands — it is the failure *channel* that was described wrongly, and it is a channel the
  `parse_error` rate does not measure.
- **Parse-failure rate is a property of the model, not just the instrument** (section 8.2).
  A weaker judge that formats badly loses more samples, so the judges being compared can end
  up with different effective *n* — and the samples it loses are plausibly the hard ones,
  which is a bias toward agreement on the easy remainder rather than a neutral shrinkage.
  The section 8.2 breakdown is therefore per run, and the intersection denominator of
  section 8.1 is reported for every pairwise comparison.
- **The schema change in section 8.3 is cheap now and expensive later.** No `ratings.sqlite`
  exists yet, so `classifier_labels` and `classifier_runs` can simply be redefined. After a
  rating sitting it is a migration over live judgments, and the harness has no migration
  machinery. If multiple judges are wanted at all, make the schema change before rating
  begins even if the extra runs happen much later.

## 12. Decision log

| Decision | Choice | Rationale |
| :-- | :-- | :-- |
| Scope | Classifier run only | §6.2/§6.3 analysis already belongs to the H1 spec's export component |
| Code location | Inside the `h1` package | Must import `h1.labels`; a separate package would duplicate the vocabulary |
| Input | `out/sample.jsonl` | Independent of rating progress; `inspect_dataset.jsonl` is per-rater and needs rating finished |
| Coverage | Full draw, 296 | Incremental batching is not implemented in the harness; a partial run only creates reveal-phase exclusions |
| Output | JSONL on the table's schema | Run stays repeatable and inspectable without touching a live judgment database |
| Judges per database | Many stored, one revealed | Judge-vs-judge is a free question; phase 2 can only show one label |
| Run identity in the schema | `(sample_id, run_id)` PK + `classifier_runs` | A bare `model_id` cannot distinguish two runs of one model at different prompt versions |
| Which run is revealed | `run_config['reveal_run_id']`, immutable | Pre-registration made a schema property, not a discipline; five stored judges make post-hoc choice a five-way forking path |
| Judge model list | Pre-registered before the labels are seen | Adding a judge after seeing disagreement and reporting the best is model shopping |
| Runs per file | One, named for model and prompt version | The header is one-per-file; N files named alike are distinguished only by a tired human's path choice |
| Cross-run comparability | `draw_sha256` enforced, prompt/renderer differences reported | A prompt edited between runs reads as a model effect; nothing fails (section 8.6) |
| Model access | OpenRouter, backend unpinned | One key covers a judge panel; `model_id` names the requested slug, not the upstream that served it (section 5.2) |
| Label casing | AEI strings verbatim, imported | `labels.py` warns that renaming breaks comparability with AEI aggregates |
| Label set | Six, natively | `None` is in the paper's prompt; no divergence exists (section 1.2) |
| Parsing location | Scorer, not solver | Labels land in the eval log and `inspect view` for free |
| Scorer correctness | Records, does not grade | No single gold target exists by design (§6.3) |
| Parse failure | Distinct from `None`, outside `LABELS`, loud | `None` is a published metric and a rater option; merging corrupts a result |
| `parse_error` at import | Row skipped, not written | `label` is NOT NULL and the reveal screen would render it; skipping composes with the existing phase-2 gate |
| `parse_error` reporting | Broken down by `n_turns` and `gwa_id` | A concentrated failure is a bias, not a nuisance (section 8.2) |
| Reveal of `None` labels | Revealed, never filtered | Filtering restricts adequacy to confident cases and inflates it |
| Import timing | After the blind phase | No gain from spending the blinding guarantee |
| Prompt storage | Content-addressed asset, single source | `prompt_version` derived; two copies reintroduce a fidelity defect already suffered once |
| Prompt oddities | Kept | Verbatim is the point; already pinned by harness tests |
| `<thinking>` | Retained | Free per-sample rationale for §6.3's systematic-vs-random question |

## Appendix A: The prompt

From Handa et al. 2025 (arXiv:2503.04761), Appendix F.3, with the departures in section 4.1.

```
Human: Consider the following conversation:

<conversation>
{conversation}
</conversation>

Your task is to analyze human-AI interactions in conversation transcripts to identify the primary collaboration pattern. Focus on how the human structures their requests and engages with the AI assistant. Analyze the interaction according to these collaboration patterns:

- Directive - Human delegates complete task execution to AI with minimal interaction
- Feedback Loop - Human and AI engage in iterative dialogue to complete task with human mainly providing feedback from the environment
- Task Iteration - Human and AI engage in iterative dialogue to complete a task with the human refining the AI outputs
- Learning - Human seeks understanding and explanation rather than direct task completion
- Validation - Human uses AI to check or validate their own work

Based on your analysis, identify which of the above is most representative of the user's response. If multiple patterns are present, select the one that is most appears most frequently. If you are unsure or there is not enough context to determine the most representative pattern, return 'None' as your answer. Use 'None' liberally---for only some conversations will this task be possible.

Before providing your final analysis for each response, use the <thinking> tags to break down your reasoning process. Consider the context, the user's words, and how they align with the defined patterns. Provide your output in the following format:

<thinking>
Your 2-3 sentence thinking about your decision. Include specific examples from the conversation and mention any relevant user response patterns observed.
</thinking>
<answer>
Your classification from the list (including only the name of the collaboration pattern) or 'None'
</answer>

Using this information, identify the primary collaboration pattern in the provided conversation. Ensure your classification is the name of a collaboration pattern or 'None'.

Assistant:
```

## References

- Handa et al. 2025, *Which Economic Tasks are Performed with AI?* (Anthropic Economic
  Index), arXiv:2503.04761 — Appendix C (validation protocol), Appendix F.3 (prompt).
- Somerstep et al. 2026, *Open Source Economic Index*, arXiv:2606.26118.
- Zhao et al. 2024, *WildChat*, arXiv:2405.01470.
- Anthropic Economic Index, sixth release,
  huggingface.co/datasets/Anthropic/EconomicIndex.
- `docs/superpowers/notes/h1-implementation-decisions.md` — what the harness build learned.
