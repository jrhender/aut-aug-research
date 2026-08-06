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
size (296 rows, but with a `conversation_hash`/`sample_id` collision) is
retained at `out/sample-superseded-296.jsonl` for audit; it was never rated
against and is not the canonical draw. See
`docs/superpowers/notes/2026-08-05-oei-format-findings.md` for the full
history.

Do not re-run the sampler command above — it would refuse to overwrite
`out/sample.jsonl` (`write_sample` raises `FileExistsError` on an existing
path) and, more importantly, both files are frozen pre-registration
artifacts that must not be regenerated, moved, or edited.

## Load a batch

    UV_CACHE_DIR=.uv-cache uv run python -c "
    from h1.db import connect, load_sample
    load_sample(connect('out/ratings.sqlite'), 'out/sample.jsonl', batch_size=100)
    "

`batch_size` is **pinned for the life of a database**: `load_sample` records
it in `run_config` on first load, and a later call against the same database
with a *different* `batch_size` raises `ValueError` rather than silently
resizing the live batch. There is no in-place resize.

To extend to a larger batch later, load the same `sample.jsonl` into a
**new** database with the larger size:

    UV_CACHE_DIR=.uv-cache uv run python -c "
    from h1.db import connect, load_sample
    load_sample(connect('out/ratings-200.sqlite'), 'out/sample.jsonl', batch_size=200)
    "

This is safe because of the `draw_order` prefix property: samples are
loaded in ascending `draw_order`, so the first 100 rows of the 200-row
database are byte-for-byte the same samples (and get the same `sample_id`s)
as the 100-row database. Existing judgments in the old database are
unaffected — they live in a separate file — but raters resuming on the new
database will see the same first 100 samples they already judged, plus 100
new ones appended after.

`load_sample` returns the parsed header dict and also writes
`run_config.n_samples_loaded` — the number of rows *actually* written,
which is `min(batch_size, len(samples in file))`. This differs from
`batch_size` if you over-request (e.g. `batch_size=1000` against the
296-row frozen draw loads all 296 and records `n_samples_loaded = 296`,
not 1000). Check `n_samples_loaded` rather than assuming `batch_size` rows
landed.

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
