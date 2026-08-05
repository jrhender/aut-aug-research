# OEI corpus format findings: O*NET join rate probe

Date: 2026-08-05
Task: Task 4 of the h1-rating-harness plan (`.superpowers/sdd/2026-08-05-h1-rating-harness/task-4-brief.md`)

## Question

The OEI corpus's `matched_tasks_filtered` column holds, per conversation, a list
of `{task_id, task_text}` structs, with the first entry treated as the primary
task. Does that primary `task_id` actually join to the O\*NET crosswalk built by
`h1.onet.load_crosswalk`, and at what rate? This determines whether the
crosswalk can be used to stratify the sampling frame by GWA (Task 6) without
introducing bias.

## Method

Ran `scripts/probe_oei.py` against the real OEI corpus (41 parquet shards,
~18 GB total under `data/`), reading only the two cheap columns
(`conversation_hash`, `matched_tasks_filtered`) via `pyarrow.parquet`
`iter_batches`, and against the real O\*NET 30.1 text release at
`data/onet/` (confirmed 30.1 via `data/onet/Data Dictionary.md` and
`Occupation Data.txt`). Probed the first 3 of 41 shards, per the script's
default and the brief's guidance (roughly 8s/shard; full-corpus reads of
`conversation.content`, ~97% of total bytes, are out of scope for this probe).

Command:

```
UV_CACHE_DIR=.uv-cache uv run python scripts/probe_oei.py \
  --oei-dir /Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad
```

## Results

- O\*NET file version: **30.1**
- Shards probed: **3 of 41** available
- Crosswalk size (sanity check): **18,796 task IDs across 37 GWAs** — matches
  the controller-verified figure exactly.
- Rows inspected: **122,511**
- Rows with >=1 matched task: **40,793 (33.3%)**
- **Primary task joins to GWA: 40,792 / 40,793 = 100.0% (>= 95% threshold met)**
- Matched-list length distribution: `{0: 81718, 1: 12206, 2: 19921, 3: 8666}`
- Distinct GWAs reached: **37** (all 37 GWAs present in the crosswalk were hit
  within just 3 shards)
- Thinnest 5 GWAs (counts within these 3 shards only):
  `[('4.A.3.a.1', 50), ('4.A.4.a.4', 29), ('4.A.4.b.5', 28), ('4.A.3.b.4', 27), ('4.A.3.a.4', 6)]`
- The single unjoined primary task_id was literal Python `None` (no task_id
  present on that struct) — not a genuine mismatched ID. No fuzzy matching,
  normalisation, or ID cleanup was applied or is needed.

## Reading of the stop condition

The join rate is 100.0%, well above the 95% threshold specified in the brief
and the plan spec (§4.2). **Proceed to Task 5/6** — the crosswalk is a
reliable join key against the OEI corpus's primary task IDs as-is; no
normalisation is warranted or was applied.

## Risk flag: GWA count vs. plan expectation

The plan (spec §10) expected roughly 40 GWAs; the crosswalk built from this
O\*NET 30.1 data actually spans **37 distinct GWAs**, all of which were
reached within just 3 of 41 shards. This is close to but below the ~40
figure — not itself alarming, but noted as called for by the brief.

Per-GWA counts observed here are from only 3/41 shards (~7% of the corpus)
and are not the final population counts Task 6 will see; even the thinnest
stratum among these 3 shards (`4.A.3.a.4`, 6 hits) is not evidence of an
underpopulated frame by itself, since the full corpus should yield roughly
14x more rows per GWA. However, the ~8x spread between the thinnest
(`4.A.3.a.4`, 6) and a mid-pack GWA in this same top-5-thinnest list
(`4.A.3.a.1`, 50) suggests GWA population sizes are uneven, which is worth
re-checking against the full corpus before finalizing the 8-per-stratum
sampling quota in Task 6, per the live risk flagged in spec §10.

## Other notes

- Only 33.3% of inspected rows have at least one matched task at all; roughly
  two-thirds of rows have an empty `matched_tasks_filtered` list. This affects
  the size of the eligible sampling frame but is a separate concern from the
  join-rate question this probe was scoped to answer.
- No production code shipped from this task, per the brief. Only the probe
  script and this findings note are new files.

## Update (Task 6): the real draw

Task 6 wired `h1.sampler` to the full 41-shard corpus and wrote the frozen
`out/sample.jsonl` pre-registration artifact. Command run:

```
UV_CACHE_DIR=.uv-cache uv run python -m h1.sampler \
  --oei-dir /Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad \
  --out out/sample.jsonl
```

### Printed header

```json
{
  "seed": 20260805,
  "per_stratum": 8,
  "sampler_version": "0.1.0",
  "oei_dir": "/Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad",
  "drawn_at": "2026-08-05T19:07:54.673092+00:00",
  "frame_stats": {
    "total": 1674316,
    "no_matched_task": 872716,
    "unmappable_task": 15,
    "mapped": 801585
  },
  "realized_allocation": {
    "4.A.1.a.1": 8, "4.A.1.a.2": 8, "4.A.1.b.1": 8, "4.A.1.b.2": 8, "4.A.1.b.3": 8,
    "4.A.2.a.1": 8, "4.A.2.a.2": 8, "4.A.2.a.3": 8, "4.A.2.a.4": 8,
    "4.A.2.b.1": 8, "4.A.2.b.2": 8, "4.A.2.b.3": 8, "4.A.2.b.4": 8, "4.A.2.b.5": 8, "4.A.2.b.6": 8,
    "4.A.3.a.1": 8, "4.A.3.a.2": 8, "4.A.3.a.3": 8, "4.A.3.a.4": 8,
    "4.A.3.b.1": 8, "4.A.3.b.4": 8, "4.A.3.b.6": 8,
    "4.A.4.a.1": 8, "4.A.4.a.2": 8, "4.A.4.a.3": 8, "4.A.4.a.4": 8, "4.A.4.a.5": 8,
    "4.A.4.a.6": 8, "4.A.4.a.7": 8, "4.A.4.a.8": 8,
    "4.A.4.b.3": 8, "4.A.4.b.4": 8, "4.A.4.b.5": 8, "4.A.4.b.6": 8,
    "4.A.4.c.1": 8, "4.A.4.c.2": 8, "4.A.4.c.3": 8
  },
  "n_selected": 296,
  "n_strata": 37
}
```

`shasum -a 256 out/sample.jsonl`:
`355aa36e9e3669c246d9cee4b2f2ed4e16ba4e0e708a46b3a9030ae190e3467c`

### realized_allocation / n_strata reading

**Every one of the 37 strata came in at exactly the 8-per-stratum quota.**
`n_selected` = 296 = 37 × 8 exactly, with **zero under-quota GWAs** — the
uneven-population risk flagged after the Task 4 probe (thinnest stratum
`4.A.3.a.4` at only 6 hits in 3/41 shards) did not materialize once the full
corpus was read: the full-frame `mapped` count is 801,585 rows across 37
GWAs (~21,665 rows/GWA on average), so even the thinnest strata cleared 8
candidates comfortably. Spec §10's live risk is resolved for this draw: no
backfilling or quota reduction was needed.

### Frame stats

Of 1,674,316 pass-1 frame rows: 872,716 (52.1%) had no matched task at all,
15 had a primary task_id absent from the crosswalk (consistent with the
Task 4 probe's ~0% unmappable rate at full-corpus scale), and 801,585
(47.9%) mapped cleanly to a GWA and entered the sampling frame.

### Performance and memory

Contrary to the ~6-10 minute estimate (roughly 8s/shard cold), pass 1 across
all 41 shards plus pass 2 completed in well under a minute end-to-end in
this environment — almost certainly because the shards were still warm in
the OS page cache from the Task 4 probe run and other recent reads in this
session. `ps` is blocked by the sandbox here, so peak RSS was not measured
directly, but the printed per-shard candidate counts climbed smoothly and
monotonically with no stalls or swapping symptoms, consistent with the
two-pass design holding (only `FRAME_COLUMNS` read in pass 1, `conversation`
read in pass 2 only for the 296 selected shard/hash pairs).

### Data-quality finding: conversation_hash is a content hash, not a row ID

`out/sample.jsonl` contains 296 sample rows but only **294 distinct
`conversation_hash` values** (and therefore only 294 distinct `sample_id`
values, since `sample_id = sha256(conversation_hash:seed)[:16]`). One hash,
`1f2041611b8beff6b7602ece1f622dba`, was drawn **three times** — once each
from shards `train-00036`, `train-00037`, and `train-00038` — all three with
byte-identical `conversation` content and the same `model`
(`gpt-4.1-mini-2025-04-14`) and `gwa_id` (`4.A.4.a.5`), but three distinct
`timestamp` values (2025-05-03, 2025-05-10, 2025-05-15). This means
`conversation_hash` in this corpus is a hash of message content, not a
unique per-submission identifier — identical conversations resubmitted at
different times collide. This is a real property of the OEI corpus, not a
sampler bug (`build_rows`/`draw` treat every frame row independently and
correctly, and the three rows are legitimately independent frame candidates
that happened to draw into the same stratum). It is flagged here because
**Task 7's SQLite schema must not assume `sample_id` or `conversation_hash`
is unique** — either the schema needs a synthetic primary key (e.g. a
row/draw-order-based ID) or `(conversation_hash, shard)` as a composite key.

## Fix round 1: the frame-wide duplication was much bigger, and the first draw was discarded

After Task 6 landed, the coordinator measured the duplication across the
**full** 801,585-row mapped frame (not just the 296 drawn rows): only
**668,365 of those rows are distinct conversations** —
**133,220 redundant rows dropped, 16.6% of the eligible frame** — and a
single `conversation_hash` recurred far more than the 3x seen in the drawn
sample (the coordinator's independent measurement found one hash appearing
24,688 times). This is much larger than the single duplicate spotted in the
296-row sample and confirms the earlier finding was the tip of a
systematic issue, not a one-off collision.

**Decision: deduplicate the frame and re-draw.** A conversation present N
times in a stratum was getting N times the selection probability of a
unique one — exactly the frequency-weighting `draw()` already refuses by
banning backfill (spec §4.4). Deduplicating restores equal
per-distinct-conversation selection probability within each stratum and
removes the `sample_id` collision at its source instead of papering over it
downstream in the rating database.

**The original `out/sample.jsonl` (SHA-256
`355aa36e9e3669c246d9cee4b2f2ed4e16ba4e0e708a46b3a9030ae190e3467c`) was never
rated against and is discarded as the canonical draw.** It was not deleted
— renamed to `out/sample-superseded-296.jsonl` as an audit trail — because
it was drawn from a frame that gave duplicated conversations elevated
selection probability, which the study's pre-registration must not be
built on.

### Implementation

Added `dedupe_by_conversation_hash(rows) -> (deduped_rows, n_dropped)` to
`src/h1/sampler.py`: a pure function that keeps the first occurrence of
each `conversation_hash` in input order and does not mutate its input. It
does **not** live inside `build_rows`, because duplicates span shards — a
per-shard dedupe would only catch collisions within a single file and miss
the vast majority. Instead it is called once in `_pass_one`, after every
shard has been streamed and the full candidate frame assembled. Since
shards are walked in `sorted()` order and batches within a shard in file
order, "first occurrence" is deterministic and reproducible. The dropped
count is surfaced as `frame_stats.duplicate_rows_dropped` in the sample
file's header (alongside `total`/`no_matched_task`/`unmappable_task`/
`mapped`) and printed in the pass-1 progress output — never hidden.

### Re-drawn header (canonical `out/sample.jsonl`)

Same command, same seed (`20260805`) and quota (`8`) as the original draw:

```json
{
  "seed": 20260805,
  "per_stratum": 8,
  "sampler_version": "0.1.0",
  "oei_dir": "/Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad",
  "drawn_at": "2026-08-05T19:29:21.769277+00:00",
  "frame_stats": {
    "total": 1674316,
    "no_matched_task": 872716,
    "unmappable_task": 15,
    "mapped": 801585,
    "duplicate_rows_dropped": 133220
  },
  "realized_allocation": {
    "4.A.1.a.1": 8, "4.A.1.a.2": 8, "4.A.1.b.1": 8, "4.A.1.b.2": 8, "4.A.1.b.3": 8,
    "4.A.2.a.1": 8, "4.A.2.a.2": 8, "4.A.2.a.3": 8, "4.A.2.a.4": 8,
    "4.A.2.b.1": 8, "4.A.2.b.2": 8, "4.A.2.b.3": 8, "4.A.2.b.4": 8, "4.A.2.b.5": 8, "4.A.2.b.6": 8,
    "4.A.3.a.1": 8, "4.A.3.a.2": 8, "4.A.3.a.3": 8, "4.A.3.a.4": 8,
    "4.A.3.b.1": 8, "4.A.3.b.4": 8, "4.A.3.b.6": 8,
    "4.A.4.a.1": 8, "4.A.4.a.2": 8, "4.A.4.a.3": 8, "4.A.4.a.4": 8, "4.A.4.a.5": 8,
    "4.A.4.a.6": 8, "4.A.4.a.7": 8, "4.A.4.a.8": 8,
    "4.A.4.b.3": 8, "4.A.4.b.4": 8, "4.A.4.b.5": 8, "4.A.4.b.6": 8,
    "4.A.4.c.1": 8, "4.A.4.c.2": 8, "4.A.4.c.3": 8
  },
  "n_selected": 296,
  "n_strata": 37
}
```

`shasum -a 256 out/sample.jsonl`:
`bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9`

**Even after deduplication, every one of the 37 strata still came in at
exactly 8** — `n_selected` = 296 = 37 × 8, zero under-quota strata. The
frame's distinct-conversation population (668,365 rows across 37 GWAs,
~18,000/GWA average) is still comfortably above the 8-per-stratum quota
everywhere, so dedupe did not exhaust any stratum.

**Verified programmatically** against the new file: `n_selected` (296)
equals the count of distinct `conversation_hash` values (296) and equals
the count of distinct `sample_id` values (296) — the collision found after
Task 6 is gone. `draw_order` is dense (`sorted(draw_order) ==
list(range(296))`).
