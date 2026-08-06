# Rating session runbook

## Environment note

In this sandbox `~/.cache/uv` is not writable. Every `uv` command needs
`UV_CACHE_DIR=.uv-cache` (a gitignored directory) or it fails with:

    Failed to initialize cache at /Users/john/.cache/uv ... Operation not permitted

All commands below assume this prefix.

## One-time setup

    UV_CACHE_DIR=.uv-cache uv sync
    export OEI=/Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad
    UV_CACHE_DIR=.uv-cache uv run python -m h1.sampler --oei-dir "$OEI" --out out/sample.jsonl
    shasum -a 256 out/sample.jsonl     # record this in the findings note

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

## Run a session

    H1_DB=out/ratings.sqlite UV_CACHE_DIR=.uv-cache uv run uvicorn h1.app:app --port 8000

Rater A opens http://localhost:8000/rate/alice, rater B /rate/bob. Use the
same rater id every session; progress resumes automatically.

## After both raters finish

    UV_CACHE_DIR=.uv-cache uv run python -c "
    from h1.analysis import agreement_report
    from h1.db import connect
    import json
    print(json.dumps(agreement_report(connect('out/ratings.sqlite'), 'alice', 'bob'), indent=2))
    "

## Phase 2 (reveal) — not yet built

Requires the classifier run to populate `classifier_labels` first. See spec §7.
