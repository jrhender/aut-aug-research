# H1 Human Rating Harness — Design

**Date:** 2026-08-05
**Status:** Approved, ready for implementation planning
**Scope:** The human rating pass for H1 (transfer), plus the stratified sampler it depends on.

## 1. Context

H1 of the research proposal claims: *the AEI classifier labels non-Claude transcripts at human-rater agreement comparable to the 90.7% reported on Claude data.* Establishing this requires human labels on a stratified sample of WildChat transcripts, against which classifier output can later be compared.

This spec covers the sampler and the human rating harness. It does **not** cover running the AEI classifier itself; that is a separate piece of work (see §7).

### 1.1 What AEI's 90.7% actually measures

Verified against Handa et al. 2025 (arXiv:2503.04761), Appendix C:

- **n = 150** conversations, not 300.
- **Protocol is an adequacy check, not blind annotation.** Raters assessed "whether the label assigned by our framework (Directive, Feedback Loop, Validation, Task Iteration, or Learning) represents the best categorization for each conversation." The rater sees the classifier's label and judges whether it is optimal.
- **Five labels.** No `none` category in the validation.
- **Sample frame** was Claude.ai conversations where users had submitted feedback — non-representative, and acknowledged as such in the paper.

An adequacy check is systematically more permissive than blind labeling. A number produced by blind annotation is therefore **not** directly comparable to 90.7%.

### 1.2 What the classifier sees

Appendix F.3 of the same paper (reproduced in full in Appendix A of this spec): the collaboration-pattern prompt receives `<conversation>{conversation}</conversation>` and the five pattern definitions. It receives **no** O\*NET task assignment and **no** conversation summary.

Consequence for this design: raters see the transcript and nothing else. Showing the assigned task would give the human information the classifier lacks, and any agreement or disagreement would be partly an artifact of that asymmetry.

### 1.3 The `None` answer

`None` is **not** one of the five collaboration patterns, but it **is** a permitted output of the prompt, and the prompt pushes toward it hard:

> If you are unsure or there is not enough context to determine the most representative pattern, return 'None' as your answer. Use 'None' liberally---for only some conversations will this task be possible.

Raters therefore get the same six answers the classifier can give. The reasoning is asymmetric: if the classifier can answer `None` and a rater cannot, every classifier-`None` item becomes an automatic disagreement, and the agreement figure is depressed by an artifact of the rating instrument rather than by anything about transfer. Given the instruction to use `None` liberally, that could affect a large share of the sample.

Note that Appendix C's validation names only the five patterns, which is consistent with AEI having validated only conversations that received one of the five — that is, excluding `None` from the validation set. That restriction cannot be applied at sampling time here, because the classifier run is deferred and its `None` items are unknown during the blind phase. It is instead applied as a filter at analysis time (§6.2). Collecting `None` and dropping it later is recoverable; forcing a rater to guess through an ambiguous transcript is not.

## 2. Scope

**In scope**

- Stratified sampler over the OEI released dataset, producing a frozen, hashable draw.
- Local two-rater annotation harness supporting a blind phase and a later reveal phase.
- Export to tidy CSV and to an Inspect-compatible dataset file.
- Agreement analysis between raters.

**Out of scope**

- Running the AEI classifier (prerequisite of the reveal phase; deferred by decision).
- H2 comparison against AEI per-task aggregates.
- Adjudication of rater disagreements into a gold standard.

## 3. Architecture

Three components connected by files rather than imports, each independently testable:

```
OEI parquet ──▶ [sampler] ──▶ sample.jsonl ──▶ [harness] ──▶ ratings.sqlite ──▶ [export] ──┬─▶ ratings.csv
 (HF, 1.67M)     (offline)     (frozen,          (FastAPI)    (append-only)                └─▶ inspect_dataset.jsonl
                                hashed)
```

`sample.jsonl` is the pre-registration artifact. Hash it once; every downstream claim then traces to a fixed draw. The harness never reads the OEI parquet, so rating cannot accidentally depend on a re-draw.

## 4. Component: Sampler

### 4.1 Input

HuggingFace `umich-fatml/OpenEconIndex` — 1.67M rows, single `train` split, 41 parquet shards, **18 GB on disk**. Relevant columns: `conversation_hash`, `conversation` (list of message structs), `turn`, `model`, `timestamp`, `matched_tasks_filtered`, `redacted`, `toxic`.

Full conversation text is present, so WildChat does not need to be fetched separately.

Three properties measured against the real data, each with a design consequence:

- **`matched_tasks_filtered` is `list<struct<task_id, task_text>>`.** Both the O\*NET task ID and its statement are present per entry, so §4.2's join is unambiguous. Observed list lengths 0–3; roughly 30% of conversations carry at least one matched task, giving a usable frame around 500k rows.
- **`conversation.content` is about 97% of the corpus by size.** Every column the sampling frame needs totals ~6 MB in memory per shard. The sampler therefore runs in two passes: build the frame and draw from cheap columns only, then fetch conversation text for the selected rows alone. Reading the corpus whole is not viable.
- **A `conversation` message is a fat struct** carrying `hashed_ip`, `header.user-agent`, `openai_id`, per-message token `usage` and moderation scores alongside `role` and `content`. Only `role` and `content` are retained. The classifier prompt receives exactly those, and carrying the rest would bloat the store and copy IP and user-agent hashes into the rating database for no purpose.

Note also that `turn` counts **user** turns (1–147) while the `conversation` list interleaves user and assistant messages (2–294). `n_turns` throughout this design means the `turn` column.

### 4.2 GWA derivation

O\*NET element IDs are hierarchically encoded: a DWA such as `4.A.2.a.1.I01.D01` contains its IWA (`4.A.2.a.1.I01`) and its GWA (`4.A.2.a.1`) as literal prefixes. The chain is therefore:

```
matched_tasks_filtered → O*NET Task ID → "Tasks to DWAs" → DWA element ID → truncate to GWA
```

No fuzzy matching and no LLM in the loop. O\*NET v30.1 tables are vendored in the OEI repository under `onet_db/`.

Since `matched_tasks_filtered` entries carry `task_id` directly, the join needs no interpretation. What remains is quantitative: **measure the share of primary task IDs that resolve to a GWA before writing sampler logic.** If it falls below 95%, stop and revisit — a low rate means the mapping is lossy in a way that could correlate with task type, and normalising it away with fuzzy matching or zero-padding would bias the strata.

### 4.3 Primary task rule

`matched_tasks_filtered` is a list; many conversations map to several tasks and therefore several GWAs. **Take the first entry as primary** and record `n_matched_tasks` as a covariate.

Rationale: excluding multi-task conversations would look cleaner but biases the sample toward short, simple interactions — precisely the axis that correlates with collaboration mode. Keeping them preserves the population and leaves the covariate available for a sensitivity check.

### 4.4 Quota and nesting

- Target **8 per GWA** across the ~40 GWAs, giving a full draw of up to ~320.
- Where a GWA has fewer than 8 available conversations, take all of them and **do not backfill** from larger strata. Backfilling reintroduces frequency-weighting through the back door. Realized *n* will land somewhat under 320; the realized allocation table is reported as-is.
- **No length, toxicity, or redaction filtering.** The proposal plans to test whether turn count alone recovers the label, so any length-based exclusion would bias exactly the quantity being measured. Toxic and redacted conversations remain in frame; the harness provides a per-item "cannot rate" escape instead (§5.4).

**Nesting.** The sampler always draws the full ~320 under a fixed seed and writes all of them. A `draw_order` column is constructed by round-robining across strata by within-stratum rank, so any prefix of `draw_order` is itself a roughly GWA-balanced stratified sample.

Batch size is a **harness-side** parameter, not a sampler-side one. `--batch 100` means "the first 100 rows in `draw_order`". Rating can therefore start at 100 and extend to 200 or the full draw later without a re-draw and without invalidating earlier judgments.

**Statistical note.** At n=100 with true agreement near 90%, the 95% interval is approximately ±6pp (roughly 84–96%). That cannot distinguish the result from AEI's 90.7% in either direction; it can only rule out a gross failure of transfer. At the full ~320 the interval tightens to approximately ±3.4pp. n=100 is a sound pilot for surfacing protocol problems, rater-time reality, and gross classifier failure; the headline H1 claim wants the full draw. At ~2–3 transcripts per GWA, per-stratum agreement is meaningless at n=100 — stratification there buys coverage breadth, not per-cell estimates.

### 4.5 Output

`sample.jsonl`, one object per selected conversation:

| field | description |
| :-- | :-- |
| `sample_id` | stable synthetic ID |
| `conversation_hash` | OEI/WildChat identifier |
| `conversation` | full message list, projected to `role` and `content` only |
| `n_turns` | user-turn count, from the `turn` column |
| `shard` | source parquet shard, so pass 2 knows where to refetch |
| `primary_task_id` | first entry of `matched_tasks_filtered` |
| `primary_task_statement` | human-readable task text |
| `gwa_id`, `gwa_name` | derived stratum |
| `n_matched_tasks` | multi-task covariate |
| `draw_order` | integer, defines batch prefixes |
| `model`, `timestamp`, `toxic`, `redacted` | passthrough covariates |

A header record carries the RNG seed, sampler version, OEI dataset revision, O\*NET version, and the realized per-GWA allocation table.

## 5. Component: Rating harness

### 5.1 Stack

FastAPI + Jinja templates + SQLite. Rater identifies at `/rate/{rater_id}`. No authentication — both raters use the same local machine at different times.

### 5.2 Protocol

Two phases, per the approved design:

- **Phase 1 (blind).** Rater assigns one of the five collaboration patterns — `Directive`, `Feedback Loop`, `Task Iteration`, `Learning`, `Validation` — or `None`, plus a confidence of low/medium/high. Yields a confusion matrix and supports the systematic-versus-random diagnosis the proposal depends on. `None` is presented as a distinct answer rather than a sixth pattern, matching the prompt's own framing (§1.3).
- **Phase 2 (reveal).** Rater sees the classifier's label and answers whether it is the best categorization. Replicates AEI's Appendix C protocol and yields a number directly comparable to 90.7%.

The gap between the two numbers is itself a result: it quantifies how much of AEI's reported figure is attributable to protocol permissiveness rather than classifier accuracy.

**Sequencing.** Phase 2 requires classifier labels to exist. By decision, the classifier run is deferred, so phase 1 runs now and phase 2 runs in a second sitting once labels are available. Two mitigations for the re-read cost and memory contamination: reshuffle display order in sitting two, and note that the reveal question is a different judgment from the blind one, so recall contaminates it less than a repeated blind label would. The harness supports both phases from the start, so sitting two requires no new code.

### 5.3 Screen

Transcript pane on the left: role-labeled turns, markdown and code rendered, full conversation with no truncation, collapsible turn groups for the long tail. Decision pane fixed on the right.

The AEI label definitions from Appendix F.3 sit in an always-available reference panel, **quoted verbatim**. The rater must apply the same definitions the classifier receives; a paraphrase would quietly become a confound. The panel also carries the prompt's own `None` guidance verbatim — including "Use 'None' liberally" — so the rater's threshold for reaching for it matches the classifier's.

### 5.4 Rater controls

Six label radios · three confidence buttons · optional free-text note · "cannot rate" escape with a reason field. Progress indicator against the live batch. Resume-where-you-left-off on restart.

### 5.5 Blinding

Enforced server-side, not in the client:

- In phase 1 the classifier label is **never serialized into the response** — not hidden with CSS, not present in the DOM.
- Every query is scoped by `rater_id`, so one rater's judgments are unreachable as the other.

Both properties get direct tests. They are the assumptions the entire result rests on.

### 5.6 Order

Each rater receives an independently shuffled permutation of the live batch, persisted at assignment time so it survives restarts.

### 5.7 Schema

| table | columns |
| :-- | :-- |
| `samples` | immutable; loaded from the frozen `sample.jsonl` |
| `assignments` | `rater_id`, `sample_id`, `display_order`, `phase` |
| `judgments` | `rater_id`, `sample_id`, `phase`, `label`, `confidence`, `adequacy`, `note`, `unratable_reason`, `started_at`, `submitted_at`, `harness_version` |
| `classifier_runs` | `run_id`, `model_id`, `prompt_version`, `renderer_version`, `draw_sha256`, `model_params`, `inspect_version`, `h1_version`, `imported_at` — one row per classifier run |
| `classifier_labels` | `sample_id`, `run_id`, `label` — PK `(sample_id, run_id)`, `run_id` a foreign key into `classifier_runs`; empty until the classifier run exists |

`label` and `confidence` are populated in phase 1; `adequacy` (boolean) in phase 2. Phase 2 records adequacy only and **no** confidence rating, keeping it faithful to AEI's Appendix C protocol. Phase 2 is gated on `classifier_labels` being populated for the live batch.

**The classifier tables carry a run dimension** so several judge models can be stored and compared in one database — section 8.3 of the classifier spec (`2026-08-05-inspect-classifier-run-design.md`) has the reasoning. Phase 2 can only show one label, so the revealed run is named by `run_config['reveal_run_id']`, immutable once set, and the phase-2 gate is evaluated against that run alone. This supersedes the single-judge `classifier_labels` shape earlier drafts of this table described, where `sample_id` was the whole primary key.

The live batch size is a harness startup flag, persisted in a `run_config` table alongside the `sample.jsonl` hash, so the batch in force at any judgment is recoverable from the database alone.

`judgments` is **append-only with revisions allowed**: a re-submit writes a new row and analysis takes the latest per `(rater_id, sample_id, phase)`. This preserves the audit trail and the timing data.

Per-judgment duration is derived from `started_at`/`submitted_at` and is worth retaining: if disagreements cluster on the fastest judgments, that indicates rater fatigue rather than genuine classifier ambiguity.

## 6. Component: Export and analysis

### 6.1 Outputs

- `ratings.csv` — tidy, one row per latest judgment.
- `inspect_dataset.jsonl` — `{input, target, metadata}` per sample, where `input` is the conversation and `target` is the human label. Lets the later classifier eval run against the same frozen draw with no rework.

### 6.2 Inter-rater analysis

- Raw 6-way agreement and Cohen's κ.
- Agreement on the derived automation/augmentation binary (automation = `directive`, `feedback_loop`; augmentation = `task_iteration`, `learning`, `validation`; `None` reported separately).
- **`None` rate per rater**, and rater-classifier concordance on `None` specifically. A large divergence here is itself a finding: it would mean the prompt's "use liberally" instruction lands differently on a human than on the model.
- **Within-bucket versus cross-bucket disagreement**, which is the split that matters for the proposal. Two raters splitting `learning` versus `validation` still agree on the quantity H2 depends on; `directive` versus `task_iteration` is a real failure.
- Agreement conditioned on confidence.

### 6.3 Classifier comparison (once labels exist)

Report agreement against **each rater separately**, plus a sensitivity restricted to items where both raters concur. No adjudicated gold standard: adjudication adds a step and a judgment call without changing the headline number.

Two denominators, both reported:

- **Full sample** — every rated item, `None` included. The honest measure of how the classifier performs on an unfiltered non-Claude corpus.
- **AEI-faithful** — restricted to items where classifier and rater both returned one of the five patterns. Closer to what Appendix C appears to have measured, and therefore the more defensible number to set beside 90.7%.

Reporting only the second would flatter the result; reporting only the first would compare unlike things. The gap between them is informative about how much of the transfer question is really about `None` calibration.

## 7. Deferred: classifier run

The reveal phase depends on it. When built, it is a small Inspect task — one sample per transcript, AEI prompt verbatim, a single model — writing to `classifier_labels`. Inspect is the right tool there specifically because its `.eval` logs stamp model ID, resolved prompt, and token usage per sample, which is the provenance the proposal promises ("judge and prompt version stamped on the output"), and because the same scaffolding scales to H2 volumes.

Inspect is **not** used for the human rating pass. Its only human-facing feature, the `human_cli` agent, is for a human performing an agentic task in a sandbox for baselining, not for a rater reading a transcript and choosing a label. There is no annotation view in `inspect view`.

## 8. Error handling

- **Sampler** fails loudly when a matched task cannot be mapped to a GWA. The unmappable rate is reported, never silently dropped.
- **Sampler** refuses to overwrite an existing `sample.jsonl`; producing a new draw requires an explicit new output path, so the frozen artifact cannot be clobbered.
- **Harness** submit is idempotent per `(rater_id, sample_id, phase)` in effect — duplicates append rather than conflict, and analysis resolves to the latest.
- **Harness** refuses to enter phase 2 for any sample lacking a `classifier_labels` row.

## 9. Testing

**Sampler**

- GWA derivation from element-ID prefixes, including malformed and unmappable IDs.
- Quota allocation with underpopulated strata; confirms no backfill occurs.
- Determinism under a fixed seed.
- `--batch 100` is a strict prefix of `--batch 320`.

**Harness**

- Phase-1 responses contain no classifier label anywhere in the payload.
- Rater A's judgments are unreachable when authenticated as rater B.
- Resume returns the correct next sample after restart.
- Submitted judgments survive a process restart.
- Phase 2 is refused when classifier labels are absent.

**End to end**

- A 5-conversation fixture corpus runs sampler → harness → export.

## 10. Risks

- **The O\*NET join rate is unmeasured.** The field format is now known (§4.1), but whether its `task_id` values actually resolve against the crosswalk is not. Measured as the first implementation step (§4.2), with a defined stop condition.
- **GWA populations are unverified.** If many GWAs hold fewer than 8 conversations, realized *n* falls short of 320 and the no-backfill rule bites harder than expected. Measured during sampler implementation; the allocation table is reported regardless.
- **Two raters, one of whom is the proposal's author.** Rater independence is procedural, not structural. Worth stating in the writeup.
- **n=100 pilot cannot adjudicate the H1 claim** (§4.4). It is a pilot, and the writeup should not present it otherwise.

## 11. Decision log

| Decision | Choice | Rationale |
| :-- | :-- | :-- |
| Scope | Human rating pass only | Classifier run deferred |
| Raters | Two, same local machine | Real inter-rater agreement, simplest build |
| Label set | 5 patterns + `None`, plus confidence | Symmetric with the classifier's permitted outputs; `None` is filterable later, a forced guess is not |
| Stratification | Equal quota per GWA | ~40 families, balanced power across task types |
| Multi-task rule | First matched task as primary | Excluding them biases toward short conversations |
| Underfull strata | No backfill | Backfill reintroduces frequency-weighting |
| Protocol | Blind, then reveal | Yields both a confusion matrix and an AEI-comparable number |
| Sequencing | Two sittings | Keeps classifier run out of scope; accepted re-read cost |
| Batching | Nested prefixes of one frozen draw | Extend without re-draw or invalidation |
| Harness | FastAPI + SQLite | Durability and audit trail over 600 judgments |
| Gold standard | None; per-rater plus concurrence sensitivity | Avoids inventing ground truth |

## Appendix A — AEI collaboration-pattern prompt, verbatim

The instrument. Reproduced exactly; the reference panel in §5.3 quotes from this and the classifier run in §7 uses it unmodified. Page-break noise from the source PDF has been removed and nothing else altered.

```
Human: Consider the following conversation:

<conversation>
{conversation}
</conversation>

Your task is to analyze human-AI interactions in conversation transcripts
to identify the primary collaboration pattern. Focus on how the human
structures their requests and engages with the AI assistant. Analyze the
interaction according to these collaboration patterns:

- Directive - Human delegates complete task execution to AI with minimal
interaction
- Feedback Loop - Human and AI engage in iterative dialogue to complete
task with human mainly providing feedback from the environment
- Task Iteration - Human and AI engage in iterative dialogue to complete a
task with the human refining the AI outputs
- Learning - Human seeks understanding and explanation rather than direct
task completion
- Validation - Human uses AI to check or validate their own work

Based on your analysis, identify which of the above is most representative
of the user's response. If multiple patterns are present, select the one
that is most appears most frequently. If you are unsure or there is not
enough context to determine the most representative pattern, return 'None'
as your answer. Use 'None' liberally---for only some conversations will
this task be possible.

Before providing your final analysis for each response, use the <thinking>
tags to break down your reasoning process. Consider the context, the user's
words, and how they align with the defined patterns. Provide your output in
the following format:

<thinking>
Your 2-3 sentence thinking about your decision. Include specific examples
from the conversation and mention any relevant user response patterns
observed.
</thinking>
<answer>
Your classification from the list (including only the name of the
collaboration pattern) or 'None'
</answer>

Using this information, identify the primary collaboration pattern in the
provided conversation. Ensure your classification is the name of a
collaboration pattern or 'None'.

Assistant:
```

Two typographical oddities in the source are preserved as-is: "most appears most frequently", and "the user's response" where "the conversation" is evidently meant. They stay uncorrected — the proposal commits to running the prompt verbatim, and silently repairing it would make the classifier run irreproducible against AEI's.
