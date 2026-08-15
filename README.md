# Is AI interaction mode a property of the task?

Research code for a study comparing **augmentation vs. automation** interaction
modes across two AI deployments. WildChat conversations (via the Open Economic
Index) are classified with the Anthropic Economic Index's own collaboration-pattern
prompt, and the resulting per-O\*NET-task augmentation shares are rank-correlated
against AEI's published shares.

Headline result: over 491 tasks, Spearman's ρ = 0.065 (95% CI −0.024 – 0.150) —
the two orderings barely agree, against a ρ = 0.91 ceiling from AEI's own
month-to-month comparison. The write-up is in [`blog-post.md`](blog-post.md).

*This work was done as a BlueDot Impact Technical AI Safety project.*

---

## Repository layout

| Path | What it holds |
| :-- | :-- |
| `src/h1/` | H1: the human rating harness — sampler, FastAPI annotation app, SQLite store, agreement analysis |
| `src/h1/classifier/` | The LLM-judge pipeline (Inspect AI task, prompt, renderer, parser, label writer). Shared by H1 and H2 |
| `src/h1/prompts/` | The AEI collaboration-pattern prompt asset, verbatim |
| `src/h2/` | H2: the rank-correlation study — frame, draw, per-task shares, statistics, analysis CLI |
| `scripts/` | One-off analyses, tables, figures, and store maintenance |
| `docs/superpowers/specs/` | Design docs (pre-registration lives here) |
| `docs/superpowers/plans/` | Implementation plans |
| `docs/superpowers/notes/` | Runbooks and implementation-decision notes |
| `tests/`, `tests/h2/`, `tests/classifier/` | 28 test modules; documented baseline is 322 passing |
| `data/onet/` | O\*NET v30.1 text release (gitignored) |
| `out/` | Draws, labels, results, figures. Gitignored **except** the two frozen H1 draws |

Console scripts (declared in `pyproject.toml`):

| Command | Module | Purpose |
| :-- | :-- | :-- |
| `h1-classify` | `h1.classifier.cli` | Run the judge over a frozen draw, write a label file |
| `h1-import-labels` | `h1.import_cli` | Load a label file into the rating store |
| `h2-draw` | `h2.sampler` | Draw the task-stratified H2 sample |
| `h2-analyze` | `h2.cli` | Run the H2 rank-correlation test |

## Datasets

- **Open Economic Index** (`umich-fatml/OpenEconIndex` on Hugging Face) — WildChat
  conversations with O\*NET task assignments already attached in
  `matched_tasks_filtered`. ~17 GB of parquet; `conversation` is ~97% of it on disk,
  which is why both samplers read it in two passes.
- **Anthropic Economic Index** — `aei_claude_ai_2026-06-26.csv` (primary comparator)
  and `aei_1p_api_2026-06-26.csv` (reference point). Gitignored; see
  [`data_documentation.md`](data_documentation.md) for the schema.
- **O\*NET v30.1 text release** — `Task Statements.txt`, `Tasks to DWAs.txt`,
  `Content Model Reference.txt`, used for the task → Generalized Work Activity
  crosswalk.

The AEI slice is pinned in `src/h2/aei.py` as pre-registration constants: period
`2026-05-01`, `geo_level=global`, `category_name=onet`, `hierarchy_level=0` (O\*NET
Task), metric `collaboration_bucket_augmentation_pct`. AEI's task split has moved
between releases, so the release file itself is pinned too.

## The instrument

Both studies use one instrument, and it is deliberately hard to change silently.

- **The prompt** is a file, `src/h1/prompts/aei_collaboration_pattern.txt`, stored
  as published (completion-format `Human:` / `Assistant:` markers included) so it can
  be diffed against AEI's appendix directly. `prompt_version` is the first 12 hex
  chars of its SHA-256, derived on read — currently `ee587f1ca019`. Editing the asset
  changes the version and invalidates comparability between runs.
- **The renderer** (`h1.classifier.render`) serializes a transcript into the prompt's
  own `Human:`/`Assistant:` convention, byte-for-byte, no whitespace normalization.
  The paper does not pin this down, so it is a real degree of freedom:
  `RENDERER_VERSION` (`1.0.0`) is stamped on every run header.
- **The label vocabulary** (`h1.labels`) is AEI's five patterns plus `None`.
  `Directive` and `Feedback Loop` are automation; `Task Iteration`, `Learning` and
  `Validation` are augmentation.
- **`parse_error` is not a label.** `None` is a judgment the prompt actively solicits
  ("Use 'None' liberally") and a published AEI metric; a parse failure is the
  instrument breaking. They are kept apart, and the parse-error rate gates
  `h1-classify`'s exit code.
- **Temperature is 0.0** and the backend is pinned through OpenRouter
  (`--model-arg 'provider={"order":["OpenAI"],"allow_fallbacks":false}'`), with the
  model args recorded in the run header so the pinning is provable after the fact.

Judge model: `openrouter/openai/gpt-5.6-luna` (OpenAI GPT-5.6 Luna).

## H1 — the human rating harness

Purpose: check the LLM judge against a human on a smaller, GWA-stratified draw.

**Sampler** (`h1.sampler`). Two passes over the OEI shards: pass 1 streams seven
cheap columns to build the frame, pass 2 reopens shards for the selected rows'
`conversation` only. Stratified by Generalized Work Activity, 8 per stratum, seed
`20260805`. Short strata contribute what they have and are **never** backfilled —
backfilling would reintroduce the frequency weighting the draw exists to remove.
`draw_order` round-robins across strata by within-stratum rank, so any prefix is
itself a roughly balanced stratified sample.

The frame is deduplicated by `conversation_hash` before drawing: the corpus repeats
conversations heavily (16.62% of the eligible frame; one hash appears 24,688 times),
and without the dedupe a repeated transcript got proportionally more selection
probability — the first draw put one transcript in 3 of 8 slots of a stratum.

Realized draw: **296 samples across 37 GWAs**, every stratum at full quota, frozen at
`out/sample.jsonl` with SHA-256 `bcf3e812d96c…`. It is tracked in git because
`header.drawn_at` embeds wall-clock time: a same-seed re-run reproduces the records
but not the published hash, and the hash is the pre-registration anchor.
`project_conversation` keeps only `role` and `content`, so `hashed_ip`, user-agent,
token usage and moderation scores never enter the rating store.

**Annotation app** (`h1.app`, FastAPI + Jinja). Blinding is structural rather than
template-level: `next_sample` joins `assignments` to `samples` only and has no path to
`classifier_labels`, so the blind page cannot render a label even by accident. The
reveal route reaches labels through a separate function, `revealed_label`, gated on
`run_config['reveal_run_id']`. Two rendering decisions are
load-bearing rather than cosmetic — `MarkdownIt("commonmark", {"html": False})`,
because transcripts are untrusted public text rendered with `| safe` and a `<style>`
block could hide the decision panel; and `breaks: True`, because CommonMark collapses
single newlines and 108 of 296 transcripts reached the rater as one run-on paragraph
while the classifier saw the newline-preserved string.

**Store** (`h1.db`, SQLite). `judgments` is append-only with revisions resolved by
`max(judgment_id)` per `(rater_id, sample_id, phase)`. `classifier_labels` is keyed by
`(sample_id, run_id)` with an enforced foreign key into `classifier_runs`, so several
judge models can be stored and compared, and no label exists without its instrument.
Which run backs the reveal phase is `run_config['reveal_run_id']`, immutable once set.

**Import** (`h1.import_labels`) enforces five rules before writing anything, in one
transaction: `parse_error` records are skipped rather than stored; import happens
after the blind phase; many runs per store but one revealed; `None` is imported like
any other label; and the file is checked against itself and against the store (a
header `draw_sha256` that disagrees with `run_config['sample_sha256']` means labels
for conversations this database does not hold).

**Analysis** (`h1.analysis`) reports raw and Cohen's-κ agreement, plus the
automation/augmentation binary computed over the five-pattern subset only, with `None`
reported separately. Folding `None` into the binary was worth up to a 16-point swing
on the headline number.

Results (`out/comparison.json`): judge vs. rater `alice` over 296 samples — 73.6% raw
agreement, κ = 0.52, 81.5% on the automation/augmentation binary; agreement runs
82.9% at one turn down to ~40% at 11+, and 97.2% / 76.1% / 57.5% by the rater's own
high / medium / low confidence. Judge vs. judge (luna-pro vs. terra) is 93.2%,
κ = 0.88.

**Known deviations.** H1 ships single-rater (`alice`, who is the author), so there is
no inter-rater κ and no human ceiling; the reveal-phase adequacy sitting was built but
never run. Full list in
[`docs/superpowers/notes/h1-implementation-decisions.md`](docs/superpowers/notes/h1-implementation-decisions.md).

## H2 — the rank-correlation study

**Frame** (`h2.frame`). Deliberately parallel to H1's, with one simplification and one
change: no O\*NET crosswalk is needed, because OEI's `task_id` and AEI's
`node_external_id` are the same Task ID space and join directly; and the stratum is
the task itself, because that is the unit the hypothesis is about. Dedupe is *imported*
from `h1.sampler` rather than reimplemented, and runs once over the whole frame after
the last shard — duplicates span shards, so a per-shard dedupe would catch only a
minority of them.

Measured frame: 1,674,316 rows → 801,585 with a matched task → **668,365 distinct
conversations** after dropping 133,220 duplicates.

**Draw** (`h2.draw`). Every task with at least `FLOOR = 25` eligible conversations that
AEI also publishes contributes `min(depth, CAP = 50)`, seed `20260810`. Two departures
from H1:

- **Per-task RNG seeding** (`random.Random(f"{seed}:{task_id}")`) rather than one walk
  over sorted strata, so each task's ordering is independent and stable — the floor can
  be reconsidered without reshuffling every other task.
- **Round-robin by within-task rank**, which makes the equal-quota *k* analyses literal
  prefixes of the file (`head -n 492` is exactly one conversation per task) and leaves a
  task-balanced partial log if a run dies. There is no resume.

Realized draw: **491 tasks, 22,441 conversations**, `out/h2_sample.jsonl`, SHA-256
`f04224034322…`. AEI publishes 2,691 tasks for the period; 491 clear the floor.

**Shares** (`h2.shares`). Built to match AEI's construction exactly, verified against
all 2,691 published tasks: `(directive + feedback_loop)` renormalized over the non-`None`
conversations reproduces the published automation share with a mean residual of 0.000
and max 0.077. So `None` leaves the denominator but stays in the data — dropping it at
import would restrict the measure to the classifier's confident cases, keeping it in
the denominator would compare a six-way share against AEI's five-way one. Every excluded
count (`n_none`, `n_parse_error`, `n_total`) travels beside the share, because a task
whose denominator was thinned carries a noisier estimate than its quota suggests.

**Statistics** (`h2.stats`), hand-rolled rather than pulled from scipy, which is not a
dependency and would be a large one for a handful of functions:

- Spearman's ρ with **average ranks for ties** — AEI publishes shares rounded to two
  decimals, so exact ties are common rather than pathological.
- **Percentile bootstrap** (2,000 resamples) that resamples *tasks*, not conversations:
  the task is the unit of analysis, and resampling conversations would treat a task's
  share as certain. Degenerate resamples are counted (`ci95_n_skipped`) rather than
  silently dropped.
- **Split-half reliability** by rank parity, stepped up with Spearman-Brown, floored at
  zero. The floor is not cosmetic: it closes a two-sided fault at the Spearman-Brown
  pole under resampling, where r = −1 made a resample degenerate while r = −0.999 sailed
  through at −1998.0.
- **Attenuation correction** on our side only. AEI publishes no per-task *n*, so
  `rho_corrected` is a partial correction and a **lower** bound on the true correlation,
  not a clean disattenuation.

**Analysis** (`h2.analysis`, driven by `h2-analyze`) emits, in one JSON: `rho` and its
CI, per-task shares with denominators, the reliability ceiling with its own bootstrap
interval, `rho_corrected`, a turn-count confound profile, per-task level differences
(reported apart from ρ on purpose — H2 is a claim about ordering, so a large level gap
beside a high ρ is coherent, not a contradiction), and a `comparator` string naming the
exact AEI slice so the result is self-describing.

Results (`out/h2_results.json`): ρ = 0.065 over 491 tasks, CI [−0.024, 0.150];
split-half reliability 0.731 [0.674, 0.775]; ρ_corrected = 0.076; median absolute level
gap 23.1 pp, mean signed −15.6 pp.

**Sensitivity checks.** Second judge (`gpt-5.6-luna-pro`) over the 8,373 conversations
both runs covered: 94.0% raw agreement, κ = 0.894
(`out/h2_judge_comparison_luna_vs_lunapro.txt`). Those 8,373 are the labels salvaged
from an abandoned run, and the draw's round-robin ordering makes them task-balanced —
ranks 0–14 complete for all 491 tasks. But `luna` and `luna-pro` are the same model
family: the pre-registered second judge was `gpt-5.6-terra`, and it was not run, so this
bounds within-family instability only. Depth sensitivity at k = 50 (ρ = 0.074; k = 100 is
identical, since the cap is 50) and against the first-party API comparator
(ρ = 0.064 over 362 tasks) — `out/h2_results_q*.json` and
`out/h2_results_1p_api.json`. Note that `--quota 50` does not filter to a depth-50
subset: `task_shares` truncates by `task_rank`, so a task with fewer than 50 candidates
contributes what it has and depth is uneven across tasks in that arm.

**Guardrails.** `h2-analyze` refuses to run when the label file's header `draw_sha256`
does not match the SHA-256 of `--sample`: labels join to the draw on `sample_id` alone,
so a mismatched pair does not error naturally — it silently correlates whatever ids
overlap. Both `write_sample` and `write_labels` refuse to overwrite an existing path.
H2 labels cannot be imported into H1's SQLite store, and that refusal is by design;
H2's analysis reads files directly and no SQLite step exists.

## Scripts

| Script | What it does |
| :-- | :-- |
| `probe_oei.py` | Measures how well OEI primary task IDs join the O\*NET crosswalk (100% over 3 shards) |
| `compare_judges.py` | Judge-vs-judge agreement between two label files: intersection size, raw agreement, Cohen's κ, marginals, confusion matrix, disagreement by turn count. Refuses a `prompt_version`/`renderer_version` mismatch, since that reads as a model effect while being nothing of the sort |
| `prepare_reveal_store.py` | Idempotent maintenance: rebuilds a stale single-judge `classifier_labels` table (only while empty) and drops stray raters |
| `export_h2_slopegraph.py` | Joins `h2_results.json`, O\*NET task statements and the DWA crosswalk into per-task chart data |
| `rank_correlation_table.py` | The headline table — AEI vs. itself a month earlier, vs. its first-party API, vs. WildChat — each on its own full overlap *and* on the 491 tasks the draw covers |
| `group_decomposition_table.py` | Splits agreement into between- and within-work-activity parts, sweeping `min_group_size` with a size-preserving permutation test |
| `confound_tables.py` | Turn-count profile and correlations, plus a three-way split-half reliability decomposition |
| `render_h2_figures.py` | Standalone publication SVG/PNG figures (each carries its own labels, caption and provenance line) |

Post-hoc scripts say so in their own docstrings. `group_decomposition_table.py` and
the reliability half of `confound_tables.py` were run *after* the work-activity figure
raised the question, are not part of H2's pre-registration, and should not be reported
as though they were. The turn-count check is the exception — design spec §9.4
pre-registers it.

## Generalized Work Activities

GWA is a formal level in O\*NET's Content Model: ~41 broad descriptions of the
behaviours involved in performing work, defined independently of any occupation or
industry. Examples from this data: Thinking Creatively, Documenting/Recording
Information, Analyzing Data or Information, Providing Consultation and Advice to Others.

The hierarchy runs:

```
Generalized Work Activity (GWA)   ~41      "Analyzing Data or Information"
  └─ Intermediate Work Activity (IWA)
      └─ Detailed Work Activity (DWA)
          └─ Task statement          ~19,000, occupation-specific
```

**How the mapping is derived.** O\*NET publishes no direct task → GWA table, so it is
reconstructed from the element-ID hierarchy: `Tasks to DWAs.txt` links each task to its
DWAs, and a DWA's element ID (e.g. `4.A.2.a.4.I09.D03`) is prefixed by its parent GWA's
ID (`4.A.2.a.4`). The five-component prefix recovers the GWA and
`Content Model Reference.txt` supplies the name. A task mapping to several GWAs takes
its most frequent one, ties broken by lowest ID.

This rule lives twice on purpose: `h1.onet.load_crosswalk` (pandas) and a four-line
reimplementation in `export_h2_slopegraph.py`, because that script runs in an
environment whose interpreter cannot load pandas. The duplication is noted in the
script's docstring so it is not mistaken for an accident.

Two caveats on the grouping. The 491 drawn tasks land in only 29 of the ~41 GWAs — a
dozen activities are absent entirely, mostly the physical and interpersonal-service ones
that do not generate chatbot conversations. And the 29 are uneven: Documenting/Recording
Information holds 87 tasks while nine GWAs hold exactly one. That imbalance is why the
group analysis carries the `min_group_size` sweep and why single-task rows are greyed
back in figure 3.

The grouping is a construction for readability, not something AEI publishes. AEI reports
at `hierarchy_level` 0 (O\*NET Task); the roll-up to GWA happens entirely on this side,
applied identically to both series.

## Reproducing

Requires Python ≥ 3.12 and [uv](https://docs.astral.sh/uv/). The OEI snapshot, the AEI
CSVs and the O\*NET release are not in the repo.

```bash
uv sync
uv run pytest -q                       # baseline: 322 passed

# H2, end to end
export OPENROUTER_API_KEY=...
uv run h2-draw --oei-dir <hf-snapshot> --out out/h2_sample.jsonl   # ~5 min, pass 1 over 17 GB
shasum -a 256 out/h2_sample.jsonl                                  # record this

uv run h1-classify \
    --sample out/h2_sample.jsonl \
    --out out/h2_labels__openrouter-openai-gpt-5.6-luna__ee587f1ca019.jsonl \
    --model openrouter/openai/gpt-5.6-luna \
    --model-arg 'provider={"order":["OpenAI"],"allow_fallbacks":false}' \
    --expect-sha256 <draw sha256>                                  # ~$9, ~1 hour floor

uv run h2-analyze \
    --labels out/h2_labels__openrouter-openai-gpt-5.6-luna__ee587f1ca019.jsonl \
    --out out/h2_results.json
```

Full operational detail — pre-flight checks, cost and runtime, what each output field
means, and what must never happen — is in
[`docs/superpowers/notes/h2-runbook.md`](docs/superpowers/notes/h2-runbook.md); the H1
equivalents are `rating-runbook.md` and `classifier-runbook.md` in the same directory.

## Limitations

- **Task assignment differs between the two sources.** AEI maps conversations to O\*NET
  tasks by clustering and tree search; OEI by embedding retrieval plus an LLM filter.
  "Task 1234" may not name quite the same set of conversations on both sides. The
  split-half reliability cannot see this: both halves of a task carry the same
  assignment, so it measures the stability of a share *given* the mapping, never whether
  the two pipelines mapped alike.
- **Level differences mix populations and judges.** WildChat averages 32.5%
  augmentation against AEI's 48.1%, and that gap mixes a genuine population difference
  with judge differences that cannot be separated here.
- **Turn count tracks the share.** Mean turns correlate with our per-task share at
  ρ = 0.56, and with AEI's at 0.06 — the confound profile is in
  `out/turn_count_*.csv`.
- **H1 is single-rater**, and that rater is the author. No inter-rater κ, no human
  ceiling.
- **The pre-registered second judge was not run.** H2's design fixes `gpt-5.6-terra`
  on the 491 rank-0 conversations; what exists is a same-family `luna-pro` comparison
  salvaged from an abandoned run. The deviation is recorded in the H2 runbook.
- **No resume** on the classification run: a run that dies partway is re-run from
  scratch to a new path, at full cost.
- **Cost cannot be read from Inspect's logs.** OpenRouter's token accounting for these
  models is unreliable — one run reported 3 input tokens for a 192,950-character prompt.
