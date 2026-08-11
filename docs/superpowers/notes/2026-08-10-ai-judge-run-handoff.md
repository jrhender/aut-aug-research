# AI judge runs — handoff to the reveal build

**Date:** 2026-08-10. Written for whoever is building the reveal phase; the
classifier side of the human-vs-AI-judge comparison is finished and this is
what it left behind.

## What exists now

Two full classifier runs over the frozen draw, both against the same
instrument (`prompt_version` `ee587f1ca019`, `renderer_version` `1.0.0`,
`temperature` 0.0), both pinned to the same OpenRouter backend
(`provider={"order":["OpenAI"],"allow_fallbacks":false}`).

| | luna-pro | terra |
| --- | --- | --- |
| `model_id` | `openrouter/openai/gpt-5.6-luna-pro` | `openrouter/openai/gpt-5.6-terra` |
| `run_id` | `XJD4hcudThF7XaRDExMiAj` | `CH4BVSp426u4SVbkKXVJWb` |
| labels | 296 | 296 |
| `parse_error` | 0 | 0 |

Both files carry `draw_sha256`
`bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9`, which
equals `run_config['sample_sha256']` in `out/ratings.sqlite` — classifier spec
section 8 rule 5 is satisfied for both.

**The artifacts are untracked**, because `out/*` and `logs/` are gitignored and
deliberately so: a label record carries `thinking` and `raw_completion`, and a
`.eval` carries the full prompt and completion for all 296 conversations.
They live in the working tree only:

- `out/classifier_labels__openrouter-openai-gpt-5.6-luna-pro__ee587f1ca019.jsonl`
  (sha256 `c0ab4baf1643cec4033727646006f1bae99f7c6a95891e995868207bba5c223c`)
- `out/classifier_labels__openrouter-openai-gpt-5.6-terra__ee587f1ca019.jsonl`
- `logs/2026-08-10T16-47-24-00-00_collaboration-pattern_2wV4CxvwZpyHmm4jfuW9bQ.eval` (luna-pro)
- `logs/2026-08-10T16-55-51-00-00_collaboration-pattern_AT7Yd8XHqQZQBPAjLjqoyi.eval` (terra)

Losing them costs a re-run, not a re-draw. A re-run gets a new `run_id` and
`written_at`, so it will not reproduce these files byte for byte.

## The dependency fix you will also need

`h1-classify` never worked against OpenRouter before today, and failed in the
worst possible way. Inspect ships the OpenRouter provider but gates it behind
`validate_openai_client("OpenRouter API")`, and `openai` was not a declared
dependency. The resulting `PrerequisiteError` is raised inside
`inspect_ai.eval`, which `cli.py` calls with `display="none"` — so the process
exited 1 having printed **nothing at all**, on either stream.

`openai>=1.0` is now in `pyproject.toml`. If the reveal build ever shells out
to the classifier, it needs this too. If you see `h1-classify` exit non-zero
and silent, suspect a swallowed `PrerequisiteError` before anything else, and
re-run the call outside `display="none"` to see it.

## Readiness for the reveal, as of this commit

Satisfied:

- Blind phase is complete: `alice` has 296 assignments and 296 judgments, all
  `phase='blind'` (rule 2 — import after the blind phase, not during).
- `classifier_labels` is already the canonical `(sample_id, run_id)` shape, so
  `scripts/prepare_reveal_store.py` has been run against this store.
- Rule 1 (skip `parse_error`) drops nothing — neither run produced any, so the
  phase-2 denominator stays 296 for either judge.
- Rule 4 (do not filter `None`) applies: luna-pro emitted 11 `None` labels and
  terra 9. They are labels, not failures, and dropping them would restrict
  adequacy to the classifier's confident cases.

Still missing, all of it on the reveal side:

- **The importer does not exist.** `classifier_labels` and `classifier_runs`
  are both 0 rows.
- **`run_config['reveal_run_id']` is unset.** `db.py:75` documents it and
  `tests/test_app.py:97` fixtures it, but nothing writes it.
- **No phase-2 route.** `app.py` only queries `phase = 'blind'` (line 148) and
  only inserts blind judgments (line 166).
- **No phase-2 assignments.** `assignments` holds `('blind', 'alice', 296)`
  and nothing else.

## Decisions already made, so you do not have to re-open them

**luna-pro is the judge for H2; terra is the sensitivity check.** The decision
was taken on judge-vs-judge evidence alone, which needs no rater time and no
reveal phase, so it did not spend any pre-registration. `run_config['reveal_run_id']`
should therefore be set to `XJD4hcudThF7XaRDExMiAj`, and it is immutable once
written.

Agreement between the two judges over the full 296 (both parsed everything, so
the intersection is the whole draw): **raw 276/296 = 93.2%, Cohen's kappa
0.876**. Marginals track closely (Directive 191/195, Learning 39/39, Task
Iteration 26/25, Feedback Loop 22/21, None 11/9, Validation 7/7). Disagreement
is 4.8% at 1 turn, 13.0% at 2-3, 13.6% at 4-10, and **0/10 at 11+** — the long
tail, where `Task Iteration` and `Feedback Loop` live, is where they agree
perfectly. `scripts/compare_judges.py` regenerates all of this.

## Two things deliberately not done

**Judge-vs-rater agreement has not been computed.** Both label files and
alice's 296 blind judgments are on disk and the join is a few lines, but
running it before `reveal_run_id` is committed would hand someone the
comparison in time to pick the comparator on it — exactly what rule 3 exists to
prevent. Set `reveal_run_id` first, then compute.

What is safe to say without computing agreement is that the marginals diverge
from both judges: alice labelled **Feedback Loop 4** where both judges said
~22, and **Learning 58** where both said 39. Marginals are not agreement, so
this does not give the adequacy rate — but the reveal will not be a formality,
and `Feedback Loop` is the likeliest place the taxonomy is being read
differently by human and judge.

**There is only one rater.** Judge-vs-alice agreement will have no human-human
baseline beside it, so a disagreement cannot be attributed to model error
rather than ordinary labelling variance. Whether H1 needs a second rater is
worth settling before phase-2 assignments are created, because it changes what
gets created.

> **Settled the same day, after this note was written:** H1 ships single-rater.
> Phase-2 assignments are for `alice` alone. `h1-implementation-decisions.md`
> §7 records the decision and its cost, including the missing human ceiling
> this section names. Still reversible — a second rater added later gets all
> 296 with their own shuffled order — but nothing is waiting on it.

## Runbook is stale on two points

`docs/superpowers/notes/classifier-runbook.md` was being edited concurrently on
2026-08-10, so it was left alone rather than risk a collision. Two corrections
it still needs:

- "Inspect 0.3.252 ships the provider" is true but incomplete — the provider is
  inert without `openai` installed, and the failure is silent (above).
- The `--model-arg` pinning example is Anthropic-specific. For
  `openai/gpt-5.6-*` the upstreams are OpenAI, Azure and (for terra) Amazon
  Bedrock, so `{"order":["OpenAI"],"allow_fallbacks":false}` is the equivalent.

## A caveat about cost figures in the `.eval` logs

**OpenRouter's token accounting for these models is unreliable — do not cost a
run from its `.eval`.** terra reported `input_tokens=3` for a 192,950-character
prompt and 63,337 input tokens for the whole run; luna-pro reported 2,196,008
for the same prompts, against ~919,000 expected from the prompt text itself.

This is a reporting fault, not a truncated prompt, and the labels are sound:
all 296 prompts are byte-identical across the two runs (verified by comparing
`messages[0].text` per `sample_id`), and terra's reasoning on that 192,950-char
sample cites specifics that appear only deep inside the transcript. Read real
cost off the OpenRouter dashboard.
