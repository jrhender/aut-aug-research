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
