# Rating session runbook

## Environment note

In some sandboxes `~/.cache/uv` is not writable. Every `uv` command then needs
`UV_CACHE_DIR=.uv-cache` (a gitignored directory) or it fails with:

    Failed to initialize cache at /Users/john/.cache/uv ... Operation not permitted

All commands below assume this prefix. Drop it where the default cache works.

`sha256sum` is the Linux hash command; on macOS it is `shasum -a 256`. The
digest is the same either way.

**Do not run `.venv/bin/python` directly.** A virtualenv is not portable across
platforms — the committed `.venv` was built on macOS, so on Linux its
interpreter symlinks dangle. `uv run` rebuilds it in place.

## One-time setup

    UV_CACHE_DIR=.uv-cache uv sync
    export OEI="$HOME/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad"
    UV_CACHE_DIR=.uv-cache uv run python -m h1.sampler --oei-dir "$OEI" --out out/sample.jsonl
    sha256sum out/sample.jsonl     # record this in the findings note

This is already done. The frozen draw lives at `out/sample.jsonl`: **296
samples across 37 GWA strata, every stratum at the full 8-per-stratum
quota**, SHA-256 `bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9`.

The sampling frame is deduplicated by `conversation_hash` before drawing —
the corpus contains a substantial fraction of duplicate rows (~16.6% of the
mapped frame), and a conversation present N times would otherwise get N
times the selection probability of a unique one within its stratum. The
header's `frame_stats.duplicate_rows_dropped` records how many rows were
removed for this draw (133,220). A superseded pre-dedupe draw of the same
size (296 rows, but only 294 distinct `conversation_hash`/`sample_id`
values — one hash was drawn 3 times) is retained at
`out/sample-superseded-296.jsonl` for audit; it was never rated against and
is not the canonical draw. See
`docs/superpowers/notes/2026-08-05-oei-format-findings.md` for the full
history.

Do not re-run the sampler command above — it would refuse to overwrite
`out/sample.jsonl` (`write_sample` raises `FileExistsError` on an existing
path) and, more importantly, both files are frozen pre-registration
artifacts that must not be regenerated, moved, or edited.

## Load a batch

Rate all 296 samples as a single batch. Load the full frozen draw in one
call:

    UV_CACHE_DIR=.uv-cache uv run python -c "
    from h1.db import connect, load_sample
    load_sample(connect('out/ratings.sqlite'), 'out/sample.jsonl', batch_size=296)
    "

`load_sample` returns the parsed header dict and also writes
`run_config.n_samples_loaded` — the number of rows *actually* written,
which is `min(batch_size, len(samples in file))`. Against the 296-row
frozen draw, `batch_size=296` and `n_samples_loaded=296` agree; check
`n_samples_loaded` rather than assuming `batch_size` rows landed if you
ever pass a different value.

### Extending mid-study is not supported

`batch_size` is **pinned for the life of a database**: `load_sample` records
it in `run_config` on first load, and a later call against the same
database with a *different* `batch_size` raises `ValueError` rather than
resizing the live batch. There is no in-place resize path, and no working
way to extend a rating session once it has begun:

- **A new database starts with zero judgments.** Loading `sample.jsonl` into
  a fresh database with a larger `batch_size` does get you more samples,
  but that database's `assignments` and `judgments` tables are empty —
  there is no judgment-migration path anywhere in the codebase. Every
  sample previously rated, including the ones that would reappear at the
  same `sample_id`, would have to be rated again from scratch.
- **In-place extension doesn't assign the new samples either.**
  `ensure_assignments` returns early once a rater already has assignment
  rows for the phase, so loading more samples into the *same* database
  would not surface them to a rater who has already started.

Spec §4.4 describes an extension workflow (start at a smaller batch,
extend to the full draw later "without invalidating earlier judgments")
that is **not implemented** by this codebase — treat that section of the
spec as aspirational, not as documentation of current behavior. Load the
full 296 up front and have raters complete it in one session series.

The `draw_order` prefix property is still real at the *sampling* level: any
prefix of `draw_order` (e.g. the first 100 rows) is a roughly GWA-balanced
sub-sample of the full 296, because `draw()` interleaves strata when
assigning `draw_order`. That matters if someone needs to re-derive a
smaller sample from the frozen artifact for some other purpose — it is not
an operational mechanism for growing a rating session already in progress.

## Run a session (phase 1, blind)

    H1_DB=out/ratings.sqlite UV_CACHE_DIR=.uv-cache uv run uvicorn h1.app:app --port 8000

Rater A opens http://localhost:8000/rate/alice. Use the same rater id every
session; progress resumes automatically. Phase 2 is the same server on
`/reveal/{rater_id}` — see "Phase 2 (reveal)" below; this section is phase 1
and its `/rate/` path only.

**H1 ships single-rater — `alice`, 296/296, blind phase complete.** Decided
2026-08-10; see §7 of `h1-implementation-decisions.md` for what that costs. A
second rater would open `/rate/bob` and get their own shuffled order, and
adding one later still works, but nothing in this runbook is waiting on it.

Any path under `/rate/` creates a rater on first request, so a typo or a stray
browser fetch becomes 296 assignment rows under a rater id nobody chose —
`image_url` did exactly that and had to be cleaned out with
`scripts/prepare_reveal_store.py --drop-rater`. Check
`SELECT rater_id, count(*) FROM assignments GROUP BY 1` before trusting a
progress count.

**Running the session inside a sandbox** needs two changes: bind to all
interfaces so the port is reachable from outside the container, and have the
host publish it.

    H1_DB=out/ratings.sqlite UV_CACHE_DIR=.uv-cache uv run uvicorn h1.app:app \
        --host 0.0.0.0 --port 8000

Then, on the host: `sbx ports <sandbox-name> --publish 8000:8000/tcp`, where
`<sandbox-name>` is `$SANDBOX_VM_ID` inside the sandbox. Raters use the host's
`localhost:8000` as above. Rating on a laptop directly needs neither step.

### Correcting a judgment

The store is append-only **with revisions allowed** (spec §5.7): re-POSTing a
sample writes a *second* row and `latest_judgments` returns the newer one, so
analysis and both exports pick up the correction automatically and the
original stays in `judgments` as an audit trail. Nothing is overwritten and
nothing needs deleting.

There is, however, no GET route that reaches an already-judged sample —
`next_sample` filters them out, so after submitting, the rater is advanced and
cannot navigate back in the browser. A misclick is corrected by re-submitting
the sample directly.

Find the sample id of the rater's most recent judgment:

    UV_CACHE_DIR=.uv-cache uv run python -c "
    from h1.db import connect
    conn = connect('out/ratings.sqlite')
    print(conn.execute(
        'SELECT sample_id FROM judgments WHERE rater_id = ?'
        ' ORDER BY judgment_id DESC LIMIT 1', ('alice',)).fetchone()[0])
    "

Then re-submit it against the running server, substituting that sample id and
the corrected label (`started_at` is required; any ISO timestamp is accepted,
and the revision's duration is not meaningful anyway):

    curl -X POST http://localhost:8000/rate/alice/SAMPLE_ID \
      -d started_at=2026-08-05T00:00:00+00:00 \
      -d label=Learning \
      -d confidence=high \
      -d note='revision: corrected misclick'

Use the `note` field to say what was corrected — it is exported per row and is
the only record of *why* a revision exists. To revise an "unratable" skip into
a real label, or vice versa, post the appropriate fields: send
`unratable_reason` alone to mark it unratable, or `label` plus `confidence`
alone to give it a label.

Verify the revision landed and that only the latest counts:

    UV_CACHE_DIR=.uv-cache uv run python -c "
    from h1.db import connect
    from h1.export import latest_judgments
    conn = connect('out/ratings.sqlite')
    print([ (r['judgment_id'], r['label']) for r in latest_judgments(conn)
            if r['rater_id'] == 'alice' and r['sample_id'] == 'SAMPLE_ID' ])
    "

Revising does not change the rater's progress count or re-open the sample in
the browser; the rater simply carries on from wherever the server left them.

## After the blind phase finishes

Two things to produce, both against `out/ratings.sqlite`. These are spec §6.1's
named deliverables.

    UV_CACHE_DIR=.uv-cache uv run python -c "
    from h1.db import connect
    from h1.export import write_inspect_dataset, write_ratings_csv

    conn = connect('out/ratings.sqlite')

    # 1. tidy CSV -- one row per latest judgment
    write_ratings_csv(conn, 'out/ratings.csv')

    # 2. Inspect dataset -- one file PER RATER; the writer takes a single
    #    rater_id and emits only that rater's labelled samples.
    write_inspect_dataset(conn, 'out/inspect_dataset_alice.jsonl', rater_id='alice')
    "

## Judge-vs-rater comparison (spec §6.3)

`comparison_report` compares any two *label sources* — a rater in a phase, or
a classifier run — so judge-vs-rater, judge-vs-judge and rater-vs-rater are one
function. It only makes sense once labels are imported and `reveal_run_id` is
registered; running it before that would let the revealed run be picked on the
comparison, which is what the pre-registration exists to prevent.

    UV_CACHE_DIR=.uv-cache uv run python -c "
    import json
    from h1.analysis import comparison_report, judge, rater
    from h1.db import connect, reveal_run_id

    conn = connect('out/ratings.sqlite')
    reports = {
        'revealed_judge_vs_alice': comparison_report(
            conn, judge(reveal_run_id(conn)), rater('alice')),
        'sensitivity_judge_vs_alice': comparison_report(
            conn, judge('CH4BVSp426u4SVbkKXVJWb'), rater('alice')),
        'judge_vs_judge': comparison_report(
            conn, judge(reveal_run_id(conn)), judge('CH4BVSp426u4SVbkKXVJWb')),
    }
    open('out/comparison.json', 'w').write(json.dumps(reports, indent=2) + '\n')
    "

**Two denominators, and they are not interchangeable.** `agreement_full` is
over every shared labelled item, `None` included — the honest measure against
an unfiltered corpus. `agreement_five_pattern` is restricted to items where
*both* sources returned one of the five patterns (`n_five_pattern`), which is
the AEI-faithful figure and the higher of the two. `binary_agreement` collapses
that same subset to automation/augmentation, so it shares a denominator with
`agreement_five_pattern` and **not** with `agreement_full`. Reporting only the
faithful one flatters the classifier; reporting only the full one compares
unlike things. The gap between them is mostly `None` calibration, which
`none_concordance` breaks out over the items either source called `None`.

`comparability_warnings` is empty or it is load-bearing: it fires when two runs
differ on `prompt_version`, `renderer_version` or `draw_sha256`, where a
difference reads as a model effect while being nothing of the sort (classifier
spec §8.6).

Spec §6.3 also asks for a sensitivity restricted to items where both raters
concur. `concurring_samples(conn, 'alice', 'bob')` produces that set for
`only_samples=`; it is unavailable single-rater and refuses rather than
returning an empty set.

**None of these is the adequacy number.** Phase 2 asks whether a label is the
*best* categorization, which is a different and more permissive question than
blind agreement, and it is the phase-2 figure that compares to AEI's 90.7%.

## Inter-rater agreement

**There is no agreement report.** `agreement_report` compares two raters and
this study has one, so it raises `ValueError: the two raters share no labelled
samples` for any pair involving `bob`. Everything in spec §6.2 — Cohen's κ, the
automation/augmentation binary agreement, the within- versus cross-bucket
split, per-rater `None` rate — is unavailable, not merely unrun. If a second
rater is ever added, restore the call:

    report = agreement_report(conn, 'alice', 'bob')
    open('out/agreement.json', 'w').write(json.dumps(report, indent=2) + '\n')

Note that `out/` is now mostly gitignored (only the two frozen draws are
tracked), so these outputs stay local unless deliberately added.

Reading the report, should a two-rater run ever produce one: `raw_agreement`
and `cohens_kappa` are 6-way over every
shared labelled sample, `None` included. `binary_agreement`,
`within_bucket_disagreements` and `cross_bucket_disagreements` are computed
over `n_binary` — the subset where *both* raters chose one of the five
patterns — because spec §6.2 defines the automation/augmentation binary over
the five patterns and requires `None` to be reported separately. `None` is
reported as `none_none`, `none_vs_pattern` and the per-rater `none_rate`.
Do not compare `binary_agreement` against `raw_agreement` as if they shared a
denominator; they do not.

## Phase 2 (reveal)

    H1_DB=out/ratings.sqlite UV_CACHE_DIR=.uv-cache uv run uvicorn h1.app:app --port 8000

Rater A opens http://localhost:8000/**reveal**/alice — a different path from
phase 1, same server. The screen shows the transcript, the revealed run's label
for that conversation, and one question: *"Does this label represent the best
categorization for this conversation?"* Yes or no, an optional note, and no
confidence scale — Appendix C's protocol is a yes/no adequacy check, and adding
a third answer would produce a number that no longer sits beside 90.7%.

Assignments are created on first request, in an order seeded on
`{rater}:{phase}` and therefore different from the blind order (verified: zero
positional overlap across all 296). **Only samples the revealed run labelled
are assigned**, so a parse failure drops out of phase 2 entirely rather than
being served as a question with no answer; here that excludes nothing, since
neither run produced a parse error.

Opening `/reveal/...` before `reveal_run_id` is registered returns 409 naming
the missing key rather than a blank panel.

Running inside a sandbox needs the same two changes phase 1 does — bind with
`--host 0.0.0.0` and have the host publish the port. See "Run a session"
above; it is the same server, so if phase 1 was reachable, phase 2 is.

### Correcting a phase-2 misclick

Same shape as phase 1 and the same limitation: re-POSTing writes a second row,
`latest_judgments` returns the newer one, and no GET route reaches an
already-judged sample, so the correction goes straight to the server. The form
fields differ — `adequacy`, never `label` or `confidence`:

    curl -X POST http://localhost:8000/reveal/alice/SAMPLE_ID \
      -d started_at=2026-08-10T00:00:00+00:00 \
      -d adequacy=no \
      -d 'note=revision: corrected misclick'

`adequacy` must be exactly `yes` or `no`; anything else is a 422 rather than a
silently dropped answer. Find the sample id the same way as in phase 1, adding
`AND phase = 'reveal'` to the query. As in phase 1, a revision does not change
the progress count or re-open the sample in the browser.

### Reading the result

    UV_CACHE_DIR=.uv-cache uv run python -c "
    import json
    from h1.analysis import adequacy_report
    from h1.db import connect

    report = adequacy_report(connect('out/ratings.sqlite'), 'alice')
    print(json.dumps(report, indent=2))
    open('out/adequacy.json', 'w').write(json.dumps(report, indent=2) + '\n')
    "

`adequacy_rate` is over everything judged; `adequacy_rate_five_pattern`
excludes items the classifier called `None`, because Appendix C's validation
names only the five patterns. The `None` items are still *asked* about — the
filter belongs at analysis time, not at serving time (classifier spec §8.7).

`permissiveness_gap` is the number spec §5.2 is really after: adequacy minus
blind agreement over the same items. It is how much of a published adequacy
figure comes from the protocol being permissive rather than the classifier
being right, and `adequacy_when_blind_differed` is where that gap lives — items
the rater would not have chosen but accepts as defensible once shown.

`agreement_report` and `comparison_report` both refuse a reveal-phase call by
name: phase 2 records no labels, so there is nothing for them to compare.

### The store, as of 2026-08-10

| | |
| :-- | :-- |
| `classifier_labels` | 592 rows — 296 per judge, no parse errors either side |
| `classifier_runs` | `XJD4hcudThF7XaRDExMiAj` (luna-pro), `CH4BVSp426u4SVbkKXVJWb` (terra) |
| `run_config['reveal_run_id']` | `XJD4hcudThF7XaRDExMiAj` — **immutable, already written** |
| phase-2 denominator | 296, the whole draw |

What remains is the sitting itself: nobody has answered a phase-2 question yet,
so `assignments` still holds only the 296 blind rows. They are created the
first time `/reveal/alice` is opened.

Terra's labels live in the same table and must never reach a phase-2 page.
`revealed_label` resolves `reveal_run_id` inside its own statement, so no code
path can ask it for another run's label, and the page emits exactly one
`data-classifier-label` — asserted per request against a fixture where the two
stored judges disagree on every sample.
