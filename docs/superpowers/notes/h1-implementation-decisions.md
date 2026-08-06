# H1 Rating Harness — Implementation Decisions and Known Limitations

**Date:** 2026-08-06
**Branch:** `h1-rating-harness`
**Spec:** `docs/superpowers/specs/2026-08-05-h1-human-rating-harness-design.md`
**Plan:** `docs/superpowers/plans/2026-08-05-h1-rating-harness.md`

What the build learned that the spec and plan did not know, plus every decision taken along the
way. Written for the eventual writeup — several items belong in a limitations section.

## 1. The frozen draw

| Property | Value |
| :-- | :-- |
| File | `out/sample.jsonl` (tracked in git) |
| SHA-256 | `bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9` |
| Samples | 296 |
| Strata | 37 GWAs, **every one at the full 8-per-stratum quota** |
| Seed | 20260805 |
| Superseded draw | `out/sample-superseded-296.jsonl`, SHA `355aa36e…` (pre-dedupe, retained for audit) |

**The realized ceiling is ~296, not the spec's ~320,** because the O\*NET crosswalk yields 37
GWAs rather than the assumed ~40. No stratum fell short, so the no-backfill rule never bit.

## 2. Measurements against the real corpus

- **O\*NET join rate: 100%** (40,792 / 40,793 over 3 shards; the single miss is a null `task_id`,
  correctly counted as a failure rather than dropped from the denominator). The spec's ≥95% stop
  condition passed with room to spare.
- **Frame size:** 1,674,316 rows total; 801,585 carry a matched task; **668,365 distinct
  conversations**.
- **The corpus duplicates conversations heavily: 133,220 redundant rows, 16.62% of the eligible
  frame.** One `conversation_hash` appears **24,688 times**.
- Every duplicated conversation maps to the **same GWA** — 0 conflicts across all 133,220
  duplicate occurrences — so first-occurrence dedupe is stratum-invariant.

## 3. Decisions taken during implementation

| # | Decision | Rationale |
| :-- | :-- | :-- |
| 1 | `load_crosswalk` keeps the unguarded `gwa_id_from_dwa` call | Matches spec §8's fail-loudly principle; the vendored O\*NET v30.1 data provably contains no malformed DWA rows. |
| 2 | Added a ragged-strata regression test to the sampler | The plan's nesting tests used only equal-size strata, so a regression in the batch-nesting guarantee would have passed silently. |
| 3 | **Deduplicate the frame by `conversation_hash` before drawing** | A conversation present N times received N times the selection probability — the same frequency-weighting spec §4.4 refuses when it bans backfill. The first draw put one transcript in 3 of the 8 slots of stratum `4.A.4.a.5`. |
| 4 | Rate all 296 as a single batch | See §5 — the spec's incremental-batch workflow is not implemented. |
| 5 | Commit the frozen draw to git | `header.drawn_at` embeds wall-clock time, so a same-seed re-run reproduces the records but **not** the published SHA. An untracked file plus a hash in a note is not a durable pre-registration anchor. |
| 6 | Discard the first 22 judgments and restart the blind phase | They were made before two instrument fixes (§4); 11 of the 22 were materially affected. Preserved at `out/ratings-superseded-pre-instrument-fix.sqlite`. |

## 4. Defects found in the plan itself

Both were caught by review and fixed; both would have degraded the study silently.

- **The rating page rendered untrusted transcript content as live HTML.** The plan specified
  `MarkdownIt("commonmark")` with a comment asserting it "escapes raw HTML by default". It does
  not — that preset explicitly enables HTML. A `<style>` block in any transcript could have
  hidden or restyled the decision panel; script could have rewritten the radios or auto-submitted.
  Fixed to `{"html": False}`.
- **36% of transcripts rendered as run-ons.** CommonMark collapses single newlines, so 108 of 296
  samples with 10+ line plain-text blocks displayed as continuous paragraphs — while the
  classifier receives the raw newline-preserved string. The worst case was 405 lines of source
  code as one paragraph. Fixed with `{"breaks": True}`.

Also fixed, against the plan's own text:

- **`None` was folded into the automation/augmentation binary,** contradicting spec §6.2's
  requirement to report it separately. `binary_agreement`, `within_bucket_disagreements` and
  `cross_bucket_disagreements` now cover only items where **both** raters chose one of the five
  patterns; `n_binary`, `none_none` and `none_vs_pattern` are reported alongside. On a plausible
  `None` rate this was worth up to a **16 percentage point swing** on the headline binary number.
- **Three instructions the classifier receives were missing from the rating screen,** including
  the tie-break rule *"If multiple patterns are present, select the one that is most appears most
  frequently."* That is a decision procedure, not framing: without it the rater applied an
  unstated intuition on multi-pattern conversations while the classifier applied "most frequent".

## 5. Known limitations — for the writeup

1. **Spec §4.4's incremental-batch workflow is not implemented.** The claim that rating can start
   at 100 and extend to the full draw "without invalidating earlier judgments" has no working
   path: `batch_size` is pinned for the life of a database, and in-place extension would not work
   either because `ensure_assignments` short-circuits for a rater who already has assignments, so
   newly loaded samples are never shown. The `draw_order` nesting property is still real at the
   *sampling* level. Mitigated by rating all 296 in one batch.
2. **Phase 2 (reveal) is not built** and depends on the deferred classifier run (spec §7). The
   schema, assignments, judgments and analysis all carry a `phase` column and the seams were
   verified to hold, but no test exercises the phase dimension, and `agreement_report` currently
   filters on a non-null `label`, so it would return nothing for a reveal-phase call that records
   only `adequacy`. See also `.claude/worktrees/inspect-mode-classifier/` for a pre-existing
   classifier-run design that should be reconciled before phase 2 is built.
3. **A rater cannot correct a misclick through the UI.** Revisions are supported by the write path
   and resolved correctly by analysis, but no route reaches an already-judged sample. The runbook
   documents a manual recipe.
4. **Two raters, one of whom is the proposal's author** (spec §10). Independence is procedural.
5. **`agreement_report`'s `none_rate` is computed over the co-rated set**, not each rater's total
   judgments.
6. The end-to-end test stubs pass 2 of the sampler, which needs the real parquet.

## 6. Verification performed

- 99 tests, warning-free.
- The final review loaded a copy of the real frozen artifact into a scratch database and drove
  **592 real judgments** through the full HTTP path: all 296 samples served for both raters with
  zero errors, both raters' shuffled orders showing zero positional overlap.
- **PII containment confirmed on the real artifact:** across all 1,324 messages in the draw, no
  key other than `role` and `content` exists. `hashed_ip`, `header.user-agent`, `openai_id`, token
  usage and moderation scores never entered the rating store. `ratings.csv` carries no transcript
  text.
- All five pattern definitions and the `None` guidance match Appendix A byte-for-byte, including
  the two deliberate typographical oddities, which are pinned by tests so a future grammar "fix"
  fails loudly.
- Cohen's kappa verified by hand computation on asymmetric marginals, and against a deliberately
  wrong pooled-marginal variant.
- The dedupe refactor was proven behaviour-preserving by re-running the sampler to a scratch path
  and comparing all 296 records byte-for-byte.
