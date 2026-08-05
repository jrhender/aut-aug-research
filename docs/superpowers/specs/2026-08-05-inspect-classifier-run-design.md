# Inspect Classifier Run — Design

**Date:** 2026-08-05
**Status:** Approved, ready for implementation planning
**Scope:** The AEI collaboration-pattern classifier run, built on UK AISI Inspect.

## 1. Context

This spec implements §7 ("Deferred: classifier run") of
[`2026-08-05-h1-human-rating-harness-design.md`](2026-08-05-h1-human-rating-harness-design.md),
which scopes it as:

> a small Inspect task — one sample per transcript, AEI prompt verbatim, a single model —
> writing to `classifier_labels`

Section references throughout this document, unless otherwise marked, are to that spec
("the H1 spec").

The classifier labels are needed by two consumers:

- **Phase 2 of the rating harness** (§5.2, reveal phase), which is gated on
  `classifier_labels` being populated and cannot run until this exists.
- **The classifier-versus-human comparison** (§6.3), which reports agreement against each
  rater separately.

Neither of those is built here. This spec covers producing the labels and nothing else.

### 1.1 Correction to the H1 spec, §1.3

The H1 spec states that the paper's prompt has five labels, that the sixth release's
`collaboration_none_pct` implies a taxonomy that "has since grown a sixth label, `none`",
and that the six-label choice is a divergence requiring disclosure in the
pre-registration.

The prompt text (Appendix A) shows this is not the case. The prompt defines five
collaboration *patterns* and separately, explicitly, permits `None` as an answer:

> If you are unsure or there is not enough context to determine the most representative
> pattern, return 'None' as your answer. Use 'None' liberally---for only some
> conversations will this task be possible.

`None` was available from the paper's own prompt. Consequences:

- There is no taxonomy divergence to declare in the pre-registration. **H1 spec §1.3
  should be corrected before pre-registration.**
- The rater label set (§5.2) and the classifier label set are natively identical, so the
  confusion matrix §5.2 promises is square with no special-casing.
- `none` is a substantive, expected label carrying "the task was not possible here", not a
  residual bucket. §6.2's decision to report `none` separately from the
  automation/augmentation binary is correct and unaffected.

The H1 spec's §5.3 note — that the `none` definition be marked in the rater reference
panel as having no counterpart in the paper — should also be revised. It has a
counterpart, quoted above, and raters should see it.

### 1.2 What the classifier sees

Per H1 spec §1.2 and confirmed by the prompt text: the transcript and nothing else. No
O\*NET task assignment, no conversation summary. This design introduces no additional
context, so the rater/classifier information symmetry that §1.2 establishes is preserved.

## 2. Scope

**In scope**

- The verbatim AEI collaboration-pattern prompt, stored as a content-addressed asset.
- An Inspect task: dataset loader, solver, answer-parsing scorer.
- `classifier_labels.jsonl` output on the §5.7 column schema.
- Loud, separable reporting of parse failures.

**Out of scope**

- Agreement scoring of classifier versus human (§6.2, §6.3) — that lives in the H1 spec's
  export and analysis component, operates over the ratings database, and deliberately uses
  no adjudicated gold standard. An Inspect scorer compares against a single `target` and is
  the wrong shape for it.
- The sampler, the rating harness, and the importer that loads this output into
  `ratings.sqlite`.
- H2 comparison against AEI per-task aggregates.
- Multi-model or multi-prompt comparison runs. The task is parameterized over model and
  prompt so these are possible later, but no comparison run is specified here.

## 3. Architecture

```
sample.jsonl ──▶ [inspect task] ──┬──▶ logs/*.eval          (full provenance)
 (frozen draw,                    │
  hashed)                         └──▶ classifier_labels.jsonl ──▶ [harness importer,
                                        (§5.7 schema)                not built here]
```

Consistent with H1 spec §3, components are connected by files rather than imports.

**Input is `sample.jsonl`, not `inspect_dataset.jsonl`.** The latter carries a human
`target` this task has no use for, and cannot exist until rating is complete. Reading the
frozen draw directly means the classifier run is independent of rating progress, which is
what unblocks phase 2: rating sitting one and the classifier run can proceed in either
order or concurrently.

**Output is JSONL, not a direct write to `ratings.sqlite`.** §7 says "writing to
`classifier_labels`", but that table belongs to a harness that does not yet exist. Having
this task create it would give two components ownership of one schema. The JSONL matches
the §5.7 columns exactly, so the harness's importer is a straight load.

## 4. Component: Prompt asset

The prompt lives at `prompts/aei_collaboration_pattern.txt` as a data file, never as a
string literal in code. `prompt_version` — the §5.7 column — is the first 12 hex
characters of the file's SHA-256, so it is derived on read and cannot drift from the text
it names.

### 4.1 Fidelity decisions

The prompt is reproduced from Handa et al. 2025 Appendix F.3. Three transcription
questions arose; all are recorded here because "verbatim" is only meaningful if the
departures are enumerated.

| Item | Decision | Rationale |
| :-- | :-- | :-- |
| Stray `25` between the Validation definition and "Based on your analysis" | **Removed** | A page number captured by PDF text extraction, not prompt content. |
| `the one that is most appears most frequently` | **Kept** | A typo in the original. Verbatim means verbatim; silently repairing it changes the instrument. |
| `Human:` / `Assistant:` framing | **Mapped to chat roles** | The prompt is completion-format. Everything between the markers becomes a single user message; the trailing `Assistant:` becomes the turn boundary. Recorded as a departure because it is one. |

The asset file stores the prompt in full, including the `Human:` and `Assistant:` markers,
so it can be diffed against Appendix F.3 directly. Stripping them is the loader's job, not
the asset's, and `prompt_version` therefore hashes the text as published.

### 4.2 Conversation rendering

`{conversation}` is filled with the turn list rendered as `Human:` / `Assistant:` blocks
separated by blank lines. The paper's prompt establishes that convention in its own
framing, and the source corpus (OEI over WildChat) has only `user` and `assistant` roles.

This is a real degree of freedom the paper does not pin down, and a different serialization
is a different instrument. It is therefore a pure, separately tested function, and the
renderer version is recorded in the run header (§6.2).

## 5. Component: Inspect task

### 5.1 Dataset loader

`sample.jsonl` → Inspect `Sample`s. One sample per conversation.

- `input` — the rendered conversation, substituted into the prompt template.
- `id` — `sample_id`.
- `metadata` — `conversation_hash`, `gwa_id`, `gwa_name`, `n_turns`, `n_matched_tasks`,
  `primary_task_id`, `draw_order`, `model`, `timestamp`, `toxic`, `redacted`.

Metadata is carried so the `.eval` log alone supports the covariate checks the proposal
plans — in particular whether turn count alone recovers the label, which the research
proposal names as the test of whether a high correlation is a classifier artefact.

`--limit` over `draw_order` yields the H1 spec §4.4 nesting property: the first N in
`draw_order` is a roughly GWA-balanced sample, so a 100-transcript pilot run is a strict
prefix of the full draw.

### 5.2 Solver

Prompt template plus `generate()`. A single model, per §7. Model and temperature are task
parameters; no default temperature is set beyond the provider's, and whatever is resolved
is recorded in the `.eval` log.

### 5.3 Answer parser, as a scorer

Parsing is a **scorer**, not solver-side post-processing, so that labels land in the eval
log's score column and `inspect view` gives label distribution and per-label filtering
without extra tooling.

The scorer records the label. It asserts no correctness, because there is no target — §6.3
compares against each rater separately, over in the analysis component.

Extraction: the content of `<answer>`, whitespace-trimmed, case-folded, internal spaces to
underscores. Accepted vocabulary:

| Model output | Recorded label |
| :-- | :-- |
| `Directive` | `directive` |
| `Feedback Loop` | `feedback_loop` |
| `Task Iteration` | `task_iteration` |
| `Learning` | `learning` |
| `Validation` | `validation` |
| `None` | `none` |

Anything else — missing tags, prose outside the format, an out-of-vocabulary string,
multiple `<answer>` tags with differing content — is recorded as `parse_error`, never
coerced.

The `<thinking>` block is captured verbatim into the output. It is per-sample rationale the
H1 spec did not plan for, and it is the most direct evidence available for §6.3's
systematic-versus-random question: a systematic `feedback_loop`/`task_iteration` leak biases
the automation/augmentation split, while scattered error is variance, and the two need
different downstream treatment.

## 6. Component: Output

### 6.1 Record schema

`classifier_labels.jsonl`, one object per sample. The first five fields are exactly the
§5.7 `classifier_labels` columns; the remainder are additive and can be ignored by the
importer.

| field | description |
| :-- | :-- |
| `sample_id` | joins to the harness `samples` table |
| `label` | one of the six labels, or `parse_error` |
| `model_id` | as resolved by Inspect, not as requested |
| `prompt_version` | SHA-256 prefix of the prompt asset |
| `run_id` | Inspect eval run identifier; joins back to the `.eval` log |
| `thinking` | contents of `<thinking>`, or null |
| `raw_completion` | full model output, retained when `label` is `parse_error` |

### 6.2 Run header

A header record carrying `model_id`, resolved model parameters, `prompt_version`,
`renderer_version`, `run_id`, the SHA-256 of the input `sample.jsonl`, the `inspect_ai`
version, this tool's version, and the UTC timestamp.

The `sample.jsonl` hash is the load-bearing field: it is what makes a label set
attributable to a specific frozen draw, which is the pre-registration property H1 spec §3
establishes.

## 7. The `none` / `parse_error` invariant

**`none` and `parse_error` are separate values and must never be merged.** `none` is a
substantive judgment the prompt actively solicits. `parse_error` is an instrument failure.

This is the single most important correctness property here, because the failure mode is
silent. The `augeval` bench README documents it from experience: a bad API key, an
unroutable model id, a schema-noncompliant model, and a genuinely ambiguous conversation
all landed in one `unclear` bucket, producing complete-looking runs whose every record was
`unclear` with no error raised. Merging the two here would additionally corrupt a real
result — `none` is a published AEI metric (`collaboration_none_pct`), so inflating it with
transport failures makes the comparison against the sixth release wrong rather than merely
noisy.

Accordingly:

- The two are distinct values in the output vocabulary.
- The run reports `parse_error` rate on completion.
- A `parse_error` rate above a threshold exits non-zero. Default 5%, configurable. The
  threshold is a guard against believing a broken run, not a quality bar.
- Every `parse_error` record retains `raw_completion`, so diagnosis needs no re-run.

## 8. Error handling

Mirroring H1 spec §8's posture — fail loudly, never drop silently.

- Refuses to overwrite an existing `classifier_labels.jsonl`; a new run requires an
  explicit new output path. Same reasoning the H1 spec applies to `sample.jsonl`: the
  artifact is evidence.
- **There is no append or resume.** A run either completes and writes one file, or it is
  re-run to a new path. Resume would mean a single label file spanning two model or prompt
  versions, and §6.2 records those once per file. Inspect's own log retains partial-run
  state if a run dies, so nothing is lost by re-running.
- The input `sample.jsonl` hash is recorded in the header (§6.2) so downstream consumers
  can verify attribution to a specific frozen draw.
- Reports the `parse_error` rate and exits non-zero above threshold (§7).
- Transport failures surface as Inspect errors and are visible in the log; they are not
  caught and converted to a label.

## 9. Testing

**Conversation rendering**

- Standard alternating turns.
- Non-alternating and consecutive same-role turns.
- Empty turn list, single turn, unicode and embedded markup.
- Renderer output is stable across runs (it feeds a hash).

**Answer parsing**

- All six labels, including case and internal-whitespace variants.
- Missing `<answer>` tags; prose wrapping the tags; multiple `<answer>` tags.
- Out-of-vocabulary label strings.
- `<thinking>` present, absent, and malformed.
- `none` and `parse_error` never collide — asserted directly, given §7.

**Prompt asset**

- `prompt_version` is stable for unchanged content and changes when the file changes.
- The asset contains the documented departures (§4.1) and no others.

**Output**

- Records carry all §5.7 columns.
- Overwrite refusal.
- Input-hash mismatch is detected.
- `parse_error` rate above threshold exits non-zero.

**End to end**

- A small fixture corpus through loader → solver → scorer → output, using Inspect's
  `mockllm`. No network in the test suite.

## 10. Dependencies and risks

- **`inspect_ai` is not installed** in this repository, and it must be added before any of
  this runs.
- **`sample.jsonl` does not exist yet.** The sampler is specified in H1 spec §4 but
  unbuilt. This component is built and tested against fixtures conforming to the §4.5
  schema; nothing runs on real data until the sampler lands. If §4.5's schema changes
  during sampler implementation, the loader changes with it.
- **The prompt is transcribed, not fetched.** It came from the paper rather than a
  machine-readable release, so a transcription error is possible in a way a checksum
  against an upstream artifact would rule out. §4.1 enumerates the known departures; an independent
  read of the prompt asset against Appendix F.3 is worth doing once before the run that
  produces publishable labels.
- **Conversation serialization is unpinned by the paper** (§4.2). A different rendering is
  a different instrument, and this is a plausible source of divergence from AEI's own
  results that no amount of prompt fidelity addresses.

## 11. Decision log

| Decision | Choice | Rationale |
| :-- | :-- | :-- |
| Scope | Classifier run only | §6.2/§6.3 analysis already belongs to the H1 spec's export component |
| Input | `sample.jsonl` | Independent of rating progress; `inspect_dataset.jsonl` carries an unneeded target |
| Output | JSONL on the §5.7 schema | The harness owns `ratings.sqlite`; two owners of one table is worse than one import step |
| Label set | Six, natively | `None` is in the paper's prompt; no divergence exists (§1.1) |
| Parsing location | Scorer, not solver | Labels land in the eval log and `inspect view` for free |
| Scorer correctness | Records, does not grade | No single gold target exists by design (§6.3) |
| Parse failure | Distinct from `none`, loud | `none` is a published metric; merging corrupts a result, not just a diagnostic |
| Prompt storage | Content-addressed asset | `prompt_version` derived, cannot drift from the text |
| Typo in prompt | Kept | Verbatim is the point |
| `<thinking>` | Retained | Free per-sample rationale for §6.3's systematic-vs-random question |

## Appendix A: The prompt

From Handa et al. 2025 (arXiv:2503.04761), Appendix F.3, with the departures in §4.1.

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
