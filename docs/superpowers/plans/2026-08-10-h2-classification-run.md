# H2 Classification Run Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the task-stratified draw, run the pre-registered judge over it, and compute the Spearman test of H2 against AEI's published per-task augmentation shares.

**Architecture:** A new `src/h2` package sits beside `src/h1` and imports from it rather than editing it — `h1.sampler`'s frame functions, `h1.labels.bucket`, and `h1-classify` itself are all reused unchanged. Files are joined by files, not imports: the sampler writes a frozen `out/h2_sample.jsonl`, `h1-classify` writes label JSONL, and the analysis reads those plus the AEI CSV. No SQLite is involved at any point.

**Tech Stack:** Python ≥3.12, `pyarrow` (parquet), `inspect-ai` via the existing `h1-classify`, `pytest`. No new dependencies.

## Global Constraints

- **Instrument is frozen.** `prompt_version` `ee587f1ca019`, `renderer_version` `1.0.0`, `temperature` 0.0. Never edit `src/h1/prompts/aei_collaboration_pattern.txt`.
- **Judge:** `openrouter/openai/gpt-5.6-luna-pro`, pinned `provider={"order":["OpenAI"],"allow_fallbacks":false}`. Sensitivity judge: `openrouter/openai/gpt-5.6-terra`.
- **Draw parameters, pre-registered:** `FLOOR = 25`, `CAP = 50`, `SEED = 20260810`.
- **Comparator, pre-registered:** `aei_claude_ai_2026-06-26.csv`, `geo_level == "global"`, `date_start == "2026-05-01"`, `hierarchy_level == "0"`, metric `collaboration_bucket_augmentation_pct`.
- **`None` is excluded from the share denominator but never dropped from the data.** `parse_error` rows are excluded and counted.
- **`src/h1/sampler.py` MUST NOT be modified.** Its behaviour is attested by the published SHA-256 `bcf3e812…`. Import from it; never edit it.
- **No new runtime dependencies.** `pyproject.toml` gains packages and scripts only.
- Tests live in `tests/h2/`, are plain functions (no classes), and follow the naming style of `tests/test_sampler.py`.

---

### Task 1: Let `h1-classify` pin a draw other than H1's

`cli.py:87` reads `expected = None if args.no_verify_hash else DRAW_SHA256`, where `DRAW_SHA256` is H1's draw. Running H2's draw through it today forces `--no-verify-hash`, which discards the guarantee entirely rather than redirecting it. This adds `--expect-sha256` so H2 keeps the guard.

**Files:**
- Modify: `src/h1/classifier/cli.py` (argument table ~line 27-45, and line 87)
- Test: `tests/classifier/test_cli.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `h1-classify --expect-sha256 <hex>` verifies `--sample` against `<hex>`. Precedence: `--no-verify-hash` wins over `--expect-sha256`; with neither, H1's `DRAW_SHA256` is used as before.

- [ ] **Step 1: Write the failing tests**

Add to `tests/classifier/test_cli.py`:

```python
def test_expect_sha256_accepts_a_matching_draw(tmp_path):
    draw = tmp_path / "draw.jsonl"
    draw.write_text('{"record_type": "header"}\n', encoding="utf-8")
    digest = file_sha256(draw)
    args = _parser().parse_args(
        ["--sample", str(draw), "--out", "x.jsonl", "--model", "mockllm/model",
         "--expect-sha256", digest]
    )
    assert expected_sha256(args) == digest


def test_expect_sha256_overrides_the_h1_default(tmp_path):
    args = _parser().parse_args(
        ["--sample", "d.jsonl", "--out", "x.jsonl", "--model", "mockllm/model",
         "--expect-sha256", "abc123"]
    )
    assert expected_sha256(args) == "abc123"


def test_no_verify_hash_wins_over_expect_sha256():
    args = _parser().parse_args(
        ["--sample", "d.jsonl", "--out", "x.jsonl", "--model", "mockllm/model",
         "--expect-sha256", "abc123", "--no-verify-hash"]
    )
    assert expected_sha256(args) is None


def test_default_is_still_the_h1_draw():
    args = _parser().parse_args(
        ["--sample", "d.jsonl", "--out", "x.jsonl", "--model", "mockllm/model"]
    )
    assert expected_sha256(args) == DRAW_SHA256
```

Add `expected_sha256` and `DRAW_SHA256` to that file's imports from `h1.classifier.cli` and `h1.classifier.dataset` respectively.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/classifier/test_cli.py -k expect_sha256 -v`
Expected: FAIL with `ImportError: cannot import name 'expected_sha256'`

- [ ] **Step 3: Implement**

In `src/h1/classifier/cli.py`, add to `_parser()` beside `--no-verify-hash`:

```python
    parser.add_argument(
        "--expect-sha256",
        default=None,
        metavar="HEX",
        help="pin --sample to this SHA-256 instead of the H1 draw's. Required "
        "for any draw other than out/sample.jsonl; --no-verify-hash disables "
        "checking altogether and is for fixtures only.",
    )
```

Add the helper next to it:

```python
def expected_sha256(args) -> str | None:
    """The digest --sample must match, or None to skip the check.

    Three-way rather than two, because H2 draws its own frozen sample: the
    default must stay H1's published hash, an explicit --expect-sha256 must
    redirect the guard rather than remove it, and --no-verify-hash must remain
    the only way to have no guard at all.
    """
    if args.no_verify_hash:
        return None
    return args.expect_sha256 or DRAW_SHA256
```

Replace line 87 with:

```python
    expected = expected_sha256(args)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/classifier -q`
Expected: PASS, all pre-existing tests included.

- [ ] **Step 5: Commit**

```bash
git add src/h1/classifier/cli.py tests/classifier/test_cli.py
git commit -m "Let h1-classify pin a draw other than H1's"
```

---

### Task 2: The `h2` package and its task-keyed frame

**Files:**
- Create: `src/h2/__init__.py`, `src/h2/frame.py`, `tests/h2/__init__.py`, `tests/h2/test_frame.py`
- Modify: `pyproject.toml` (line 35, `packages`)

**Interfaces:**
- Consumes: `h1.sampler.dedupe_by_conversation_hash`, `h1.sampler.project_conversation`.
- Produces: `h2.frame.build_task_rows(records, shard) -> (rows, stats)` and `h2.frame.build_frame(shard_records) -> (rows, stats)`. Each row is a dict with keys `conversation_hash`, `shard`, `n_turns`, `primary_task_id`, `primary_task_statement`, `n_matched_tasks`, `model`, `timestamp`, `toxic`, `redacted`. `stats` is a dict with keys `total`, `no_matched_task`, `null_task_id`, `mapped`, `duplicate_rows_dropped`. `h2.frame.FRAME_COLUMNS` is the parquet column list.

- [ ] **Step 1: Write the failing tests**

Create `tests/h2/__init__.py` (empty) and `tests/h2/test_frame.py`:

```python
from h2.frame import build_frame, build_task_rows


def _record(h, task_id, turn=2, n_matched=1):
    matched = [] if task_id is None else [
        {"task_id": task_id, "task_text": f"statement {task_id}"}
    ] * n_matched
    return {
        "conversation_hash": h,
        "turn": turn,
        "model": "gpt-4.1-mini",
        "timestamp": "2025-05-03",
        "toxic": False,
        "redacted": False,
        "matched_tasks_filtered": matched,
    }


def test_keys_rows_on_the_primary_task_id():
    rows, _ = build_task_rows([_record("a", "18924")], "train-00000")
    assert rows[0]["primary_task_id"] == "18924"
    assert rows[0]["shard"] == "train-00000"
    assert rows[0]["n_turns"] == 2


def test_uses_the_first_matched_task_as_primary():
    rec = _record("a", "111")
    rec["matched_tasks_filtered"] = [
        {"task_id": "111", "task_text": "first"},
        {"task_id": "222", "task_text": "second"},
    ]
    rows, _ = build_task_rows([rec], "s")
    assert rows[0]["primary_task_id"] == "111"
    assert rows[0]["n_matched_tasks"] == 2


def test_counts_rows_with_no_matched_task_without_hiding_them():
    rows, stats = build_task_rows([_record("a", None), _record("b", "1")], "s")
    assert len(rows) == 1
    assert stats["no_matched_task"] == 1
    assert stats["total"] == 2
    assert stats["mapped"] == 1


def test_counts_a_null_task_id_separately():
    rec = _record("a", "x")
    rec["matched_tasks_filtered"] = [{"task_id": None, "task_text": "t"}]
    rows, stats = build_task_rows([rec], "s")
    assert rows == []
    assert stats["null_task_id"] == 1


def test_build_frame_dedupes_across_shards():
    # The same conversation_hash in two different shards must collapse to one
    # row. A per-shard dedupe would keep both and hand that conversation twice
    # the selection probability of a unique one.
    stream = [
        ("shard-a", [_record("dup", "1"), _record("x", "1")]),
        ("shard-b", [_record("dup", "1"), _record("y", "2")]),
    ]
    rows, stats = build_frame(stream)
    assert [r["conversation_hash"] for r in rows] == ["dup", "x", "y"]
    assert stats["duplicate_rows_dropped"] == 1
    assert stats["total"] == 4
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/h2/test_frame.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h2'`

- [ ] **Step 3: Implement**

Create `src/h2/__init__.py`:

```python
"""H2: task-invariance of the automation/augmentation split."""

__version__ = "0.1.0"
```

Create `src/h2/frame.py`:

```python
"""The H2 sampling frame: OEI conversations keyed by primary O*NET task.

Deliberately parallel to `h1.sampler.build_rows`, with one simplification and
one change. The simplification: no O*NET crosswalk. OEI's `task_id` and AEI's
`node_external_id` are the same Task ID space and join directly, so H1's
task -> GWA lookup has no counterpart here. The change: the stratum is the task
itself, because that is the unit H2's hypothesis is about.

Dedupe is imported from `h1.sampler` rather than reimplemented. It is the fix
that cost H1 its first draw, and two copies of it would be two things to keep
right.
"""

from collections import Counter
from collections.abc import Iterable

from h1.sampler import dedupe_by_conversation_hash

# Everything the frame needs, and nothing else. `conversation` is ~97% of the
# corpus on disk and is fetched in pass 2 for selected rows only.
FRAME_COLUMNS = [
    "conversation_hash",
    "turn",
    "model",
    "timestamp",
    "toxic",
    "redacted",
    "matched_tasks_filtered",
]


def build_task_rows(records: list[dict], shard: str) -> tuple[list[dict], dict]:
    """One shard's frame rows, tagged with their primary task."""
    rows: list[dict] = []
    stats = Counter({"total": 0, "no_matched_task": 0, "null_task_id": 0})
    for record in records:
        stats["total"] += 1
        matched = list(record["matched_tasks_filtered"] or [])
        if not matched:
            stats["no_matched_task"] += 1
            continue
        task_id = matched[0].get("task_id")
        if task_id is None:
            stats["null_task_id"] += 1
            continue
        rows.append(
            {
                "conversation_hash": record["conversation_hash"],
                "shard": shard,
                "n_turns": int(record["turn"]),
                "primary_task_id": str(task_id),
                "primary_task_statement": matched[0].get("task_text", ""),
                "n_matched_tasks": len(matched),
                "model": record["model"],
                "timestamp": str(record["timestamp"]),
                "toxic": bool(record["toxic"]),
                "redacted": bool(record["redacted"]),
            }
        )
    stats["mapped"] = len(rows)
    return rows, dict(stats)


def build_frame(
    shard_records: Iterable[tuple[str, list[dict]]]
) -> tuple[list[dict], dict]:
    """Assemble every shard's rows, then dedupe once over the whole frame.

    The dedupe must run after the last shard, never per shard or per batch:
    duplicates span shards, so an early dedupe catches only collisions inside
    one file and lets the majority through silently.
    """
    rows: list[dict] = []
    totals: Counter = Counter()
    for shard_name, records in shard_records:
        got, stats = build_task_rows(records, shard_name)
        rows.extend(got)
        totals.update(stats)
    rows, n_dropped = dedupe_by_conversation_hash(rows)
    totals["duplicate_rows_dropped"] = n_dropped
    totals["mapped"] = len(rows)
    return rows, dict(totals)
```

In `pyproject.toml`, change line 35:

```toml
packages = ["src/h1", "src/h2"]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/h2/test_frame.py -v`
Expected: PASS, 5 tests.

- [ ] **Step 5: Commit**

```bash
git add src/h2/ tests/h2/ pyproject.toml
git commit -m "Add the h2 package and its task-keyed sampling frame"
```

---

### Task 3: The floor-and-cap draw

The nesting property is load-bearing — §9.1's primary analysis is a literal prefix of the file — so it gets its own tests rather than being assumed.

**Files:**
- Create: `src/h2/draw.py`, `tests/h2/test_draw.py`

**Interfaces:**
- Consumes: `h2.frame` row dicts (key `primary_task_id`).
- Produces: `h2.draw.draw(rows, floor=FLOOR, cap=CAP, seed=SEED) -> list[dict]`, each row gaining a `draw_order` int and a `task_rank` int. Constants `FLOOR = 25`, `CAP = 50`, `SEED = 20260810`. Also `h2.draw.eligible_tasks(rows, published, floor) -> set[str]`.

- [ ] **Step 1: Write the failing tests**

Create `tests/h2/test_draw.py`:

```python
from h2.draw import draw, eligible_tasks


def _rows(counts: dict[str, int]) -> list[dict]:
    return [
        {"conversation_hash": f"{task}-{i}", "primary_task_id": task}
        for task, n in counts.items()
        for i in range(n)
    ]


def _per_task(rows):
    out = {}
    for r in rows:
        out[r["primary_task_id"]] = out.get(r["primary_task_id"], 0) + 1
    return out


def test_tasks_below_the_floor_are_excluded_entirely():
    out = draw(_rows({"A": 30, "B": 24}), floor=25, cap=50)
    assert _per_task(out) == {"A": 30}


def test_depth_is_capped_but_not_padded():
    out = draw(_rows({"A": 80, "B": 30}), floor=25, cap=50)
    assert _per_task(out) == {"A": 50, "B": 30}


def test_short_tasks_are_never_backfilled_from_long_ones():
    out = draw(_rows({"A": 80, "B": 26}), floor=25, cap=50)
    assert _per_task(out)["B"] == 26


def test_draw_order_is_dense():
    out = draw(_rows({"A": 30, "B": 30}), floor=25, cap=50)
    assert [r["draw_order"] for r in out] == list(range(len(out)))


def test_the_first_k_per_task_form_a_literal_prefix():
    # The primary analysis is equal-quota k=25 over every task. Round-robin by
    # within-task rank is what makes that a prefix of the file rather than a
    # filter over it.
    out = draw(_rows({"A": 40, "B": 40, "C": 40}), floor=25, cap=50)
    prefix = out[: 3 * 25]
    assert _per_task(prefix) == {"A": 25, "B": 25, "C": 25}
    assert all(r["task_rank"] < 25 for r in prefix)


def test_raising_the_cap_only_appends_within_each_task():
    # Per-task seeding exists so that changing the cap -- or the task list --
    # cannot reshuffle a task's ordering. A shared RNG walked over sorted tasks
    # would fail this.
    small = draw(_rows({"A": 80, "B": 80}), floor=25, cap=30)
    large = draw(_rows({"A": 80, "B": 80}), floor=25, cap=50)
    for task in ("A", "B"):
        s = [r["conversation_hash"] for r in small if r["primary_task_id"] == task]
        l = [r["conversation_hash"] for r in large if r["primary_task_id"] == task]
        assert l[: len(s)] == s


def test_adding_a_task_does_not_reshuffle_the_others():
    before = draw(_rows({"A": 40}), floor=25, cap=50)
    after = draw(_rows({"A": 40, "ZZ": 40}), floor=25, cap=50)
    a_before = [r["conversation_hash"] for r in before]
    a_after = [r["conversation_hash"] for r in after if r["primary_task_id"] == "A"]
    assert a_before == a_after


def test_the_draw_is_reproducible():
    rows = _rows({"A": 40, "B": 40})
    assert [r["conversation_hash"] for r in draw(rows, 25, 50)] == [
        r["conversation_hash"] for r in draw(rows, 25, 50)
    ]


def test_eligible_tasks_intersects_the_floor_with_the_published_set():
    rows = _rows({"A": 30, "B": 24, "C": 30})
    assert eligible_tasks(rows, published={"A", "B"}, floor=25) == {"A"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/h2/test_draw.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h2.draw'`

- [ ] **Step 3: Implement**

Create `src/h2/draw.py`:

```python
"""The H2 draw: every eligible task contributes min(depth, cap) conversations.

Two departures from `h1.sampler.draw`, both deliberate.

Per-task RNG seeding. H1 walks one `random.Random(seed)` over sorted strata, so
each stratum's shuffle depends on how many were shuffled before it -- revising
the floor, or the task list, reshuffles everything. Seeding per task makes each
task's ordering independent and stable, which is what makes the nesting below
hold and lets the floor be reconsidered without invalidating the draw.

Round-robin by within-task rank. H1 round-robins so a rater stopping partway
still holds a balanced sample. There is no human in H2's loop; here it makes the
equal-quota k analyses literal prefixes of the file, and leaves a task-balanced
partial log if a run dies -- and there is no resume.
"""

import random
from collections import defaultdict

FLOOR = 25
CAP = 50
SEED = 20260810


def eligible_tasks(rows: list[dict], published: set[str], floor: int = FLOOR) -> set[str]:
    """Tasks with at least `floor` conversations that AEI also publishes."""
    depth: dict[str, int] = defaultdict(int)
    for row in rows:
        depth[row["primary_task_id"]] += 1
    return {t for t, n in depth.items() if n >= floor and t in published}


def draw(
    rows: list[dict], floor: int = FLOOR, cap: int = CAP, seed: int = SEED
) -> list[dict]:
    """Draw min(depth, cap) from every task with at least `floor` candidates.

    A task short of the cap contributes what it has and is never topped up from
    another task; backfilling would reintroduce the frequency weighting the
    frame dedupe exists to remove.
    """
    by_task: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_task[row["primary_task_id"]].append(row)

    selected: dict[str, list[dict]] = {}
    for task_id in sorted(by_task):
        pool = list(by_task[task_id])
        if len(pool) < floor:
            continue
        random.Random(f"{seed}:{task_id}").shuffle(pool)
        selected[task_id] = pool[:cap]

    ordered: list[dict] = []
    for rank in range(cap):
        for task_id in sorted(selected):
            if rank < len(selected[task_id]):
                row = dict(selected[task_id][rank])
                row["task_rank"] = rank
                ordered.append(row)

    for i, row in enumerate(ordered):
        row["draw_order"] = i
    return ordered
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/h2/test_draw.py -v`
Expected: PASS, 9 tests.

- [ ] **Step 5: Commit**

```bash
git add src/h2/draw.py tests/h2/test_draw.py
git commit -m "Add the H2 floor-and-cap draw, nested by construction"
```

---

### Task 4: The sampler CLI and the frozen draw

**Files:**
- Create: `src/h2/sampler.py`, `tests/h2/test_sampler.py`
- Modify: `pyproject.toml` (`[project.scripts]`)

**Interfaces:**
- Consumes: `h2.frame.build_frame`, `h2.frame.FRAME_COLUMNS`, `h2.draw.draw`, `h2.draw.eligible_tasks`, `h1.sampler.project_conversation`, `h2.aei.published_tasks` (Task 5 — implement Task 5 before running this task's CLI end to end; the unit tests here do not need it).
- Produces: console script `h2-draw`; `h2.sampler.write_sample(path, rows, header)`; `h2.sampler.sample_id(conversation_hash, seed) -> str`.

- [ ] **Step 1: Write the failing tests**

Create `tests/h2/test_sampler.py`:

```python
import json

import pytest

from h2.sampler import sample_id, write_sample


def test_sample_id_is_stable_and_seed_dependent():
    a = sample_id("abc", 20260810)
    assert a == sample_id("abc", 20260810)
    assert a != sample_id("abc", 20260805)
    assert len(a) == 16


def test_write_sample_emits_a_header_then_records(tmp_path):
    path = tmp_path / "h2_sample.jsonl"
    write_sample(path, [{"conversation_hash": "a"}], {"seed": 1, "n_selected": 1})
    lines = [json.loads(l) for l in path.read_text().splitlines()]
    assert lines[0]["record_type"] == "header"
    assert lines[0]["seed"] == 1
    assert lines[1]["record_type"] == "sample"
    assert lines[1]["conversation_hash"] == "a"


def test_write_sample_refuses_to_clobber_a_frozen_draw(tmp_path):
    # The draw is a pre-registration artifact. Overwriting one silently would
    # let a re-run replace the file its published hash names.
    path = tmp_path / "h2_sample.jsonl"
    write_sample(path, [], {})
    with pytest.raises(FileExistsError):
        write_sample(path, [], {})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/h2/test_sampler.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h2.sampler'`

- [ ] **Step 3: Implement**

Create `src/h2/sampler.py`:

```python
"""Draw the H2 task-stratified sample and freeze it.

Two passes, as in H1: pass 1 streams the cheap frame columns from every shard,
pass 2 reopens shards for the selected rows only. `conversation` is ~97% of the
corpus on disk, so reading it for the whole frame would be the difference
between minutes and hours.
"""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

import h2
from h1.sampler import project_conversation
from h2.aei import AEI_CSV, METRIC, PERIOD, published_tasks
from h2.draw import CAP, FLOOR, SEED, draw, eligible_tasks
from h2.frame import FRAME_COLUMNS, build_frame


def sample_id(conversation_hash: str, seed: int) -> str:
    return hashlib.sha256(f"{conversation_hash}:{seed}".encode()).hexdigest()[:16]


def write_sample(path, rows: list[dict], header: dict) -> None:
    """Write the frozen draw. Refuses to clobber an existing one."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(
            f"{path} exists; the frozen draw is immutable, choose a new path"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps({"record_type": "header", **header}) + "\n")
        for row in rows:
            fh.write(json.dumps({"record_type": "sample", **row}) + "\n")


def _pass_one(shards: list[Path]) -> tuple[list[dict], dict]:
    def _stream() -> Iterable[tuple[str, list[dict]]]:
        for i, shard in enumerate(shards, 1):
            pf = pq.ParquetFile(shard)
            for batch in pf.iter_batches(batch_size=8192, columns=FRAME_COLUMNS):
                yield shard.name, batch.to_pylist()
            print(f"  pass 1: {i}/{len(shards)} shards streamed", flush=True)

    rows, stats = build_frame(_stream())
    print(
        f"  pass 1: dropped {stats['duplicate_rows_dropped']} duplicate-conversation "
        f"rows, {len(rows)} distinct candidates remain",
        flush=True,
    )
    return rows, stats


def _pass_two(oei_dir: Path, selected: list[dict]) -> None:
    wanted: dict[str, list[dict]] = defaultdict(list)
    for row in selected:
        wanted[row["shard"]].append(row)
    for shard_name, rows in wanted.items():
        by_hash = {r["conversation_hash"]: r for r in rows}
        pf = pq.ParquetFile(oei_dir / "data" / shard_name)
        for batch in pf.iter_batches(
            batch_size=2048, columns=["conversation_hash", "conversation"]
        ):
            hashes = batch.column("conversation_hash").to_pylist()
            if not any(h in by_hash for h in hashes):
                continue
            convos = batch.column("conversation").to_pylist()
            for h, convo in zip(hashes, convos):
                if h in by_hash:
                    by_hash[h]["conversation"] = project_conversation(convo)
        print(f"  pass 2: {shard_name} done", flush=True)
    missing = [r["conversation_hash"] for r in selected if "conversation" not in r]
    if missing:
        raise RuntimeError(
            f"no conversation text found for {len(missing)} rows: {missing[:5]}"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="Draw the H2 task-stratified sample.")
    ap.add_argument("--oei-dir", type=Path, required=True)
    ap.add_argument("--aei-csv", type=Path, default=Path(AEI_CSV))
    ap.add_argument("--out", type=Path, default=Path("out/h2_sample.jsonl"))
    ap.add_argument("--floor", type=int, default=FLOOR)
    ap.add_argument("--cap", type=int, default=CAP)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()

    shards = sorted(args.oei_dir.rglob("*.parquet"))
    if not shards:
        raise SystemExit(f"no parquet under {args.oei_dir}")

    published = published_tasks(args.aei_csv)
    print(f"AEI publishes {len(published)} tasks for {PERIOD}")

    print(f"pass 1: building frame from {len(shards)} shards")
    rows, stats = _pass_one(shards)

    keep = eligible_tasks(rows, published, args.floor)
    rows = [r for r in rows if r["primary_task_id"] in keep]
    print(f"{len(keep)} tasks clear the floor of {args.floor} and are published by AEI")

    selected = draw(rows, floor=args.floor, cap=args.cap, seed=args.seed)
    print(f"selected {len(selected)} rows; pass 2: fetching conversation text")
    _pass_two(args.oei_dir, selected)

    for row in selected:
        row["sample_id"] = sample_id(row["conversation_hash"], args.seed)

    allocation = Counter(r["primary_task_id"] for r in selected)
    header = {
        "seed": args.seed,
        "floor": args.floor,
        "cap": args.cap,
        "sampler_version": h2.__version__,
        "oei_dir": str(args.oei_dir),
        "aei_csv": str(args.aei_csv),
        "aei_period": PERIOD,
        "aei_metric": METRIC,
        "drawn_at": datetime.now(UTC).isoformat(),
        "frame_stats": stats,
        "n_published_tasks": len(published),
        "realized_allocation": dict(sorted(allocation.items())),
        "n_selected": len(selected),
        "n_tasks": len(allocation),
    }
    write_sample(args.out, selected, header)
    print(json.dumps({k: v for k, v in header.items() if k != "realized_allocation"}, indent=2))


if __name__ == "__main__":
    main()
```

In `pyproject.toml`, add under `[project.scripts]`:

```toml
h2-draw = "h2.sampler:main"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/h2 -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/h2/sampler.py tests/h2/test_sampler.py pyproject.toml
git commit -m "Add the h2-draw sampler and its frozen, hashable output"
```

---

### Task 5: The AEI comparator

**Files:**
- Create: `src/h2/aei.py`, `tests/h2/test_aei.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `h2.aei.published_tasks(csv_path) -> set[str]`; `h2.aei.augmentation_shares(csv_path) -> dict[str, float]`; constants `AEI_CSV`, `PERIOD = "2026-05-01"`, `METRIC = "collaboration_bucket_augmentation_pct"`, `SOURCE_NOTE`.

- [ ] **Step 1: Write the failing tests**

Create `tests/h2/test_aei.py`:

```python
from h2.aei import augmentation_shares, published_tasks

HEADER = (
    "date_start,date_end,geo_id,geo_level,category_name,hierarchy_level,"
    "metric_id,value,node_name,node_external_id\n"
)


def _row(task="18924", metric="collaboration_bucket_augmentation_pct", value="51.5",
         level="0", geo="global", period="2026-05-01", category="onet"):
    return (
        f"{period},2026-06-01,GLOBAL,{geo},{category},{level},{metric},{value},"
        f"Some task,{task}\n"
    )


def _csv(tmp_path, body):
    p = tmp_path / "aei.csv"
    p.write_text(HEADER + body, encoding="utf-8")
    return p


def test_reads_the_task_level_global_augmentation_share(tmp_path):
    p = _csv(tmp_path, _row())
    assert augmentation_shares(p) == {"18924": 51.5}
    assert published_tasks(p) == {"18924"}


def test_ignores_other_hierarchy_levels(tmp_path):
    p = _csv(tmp_path, _row(task="A") + _row(task="B", level="1"))
    assert set(augmentation_shares(p)) == {"A"}


def test_ignores_other_geographies_periods_and_categories(tmp_path):
    body = (
        _row(task="A")
        + _row(task="B", geo="country")
        + _row(task="C", period="2026-04-01")
        + _row(task="D", category="request")
    )
    assert set(augmentation_shares(_csv(tmp_path, body))) == {"A"}


def test_ignores_other_metrics(tmp_path):
    body = _row(task="A") + _row(task="B", metric="collaboration_bucket_automation_pct")
    assert set(augmentation_shares(_csv(tmp_path, body))) == {"A"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/h2/test_aei.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h2.aei'`

- [ ] **Step 3: Implement**

Create `src/h2/aei.py`:

```python
"""AEI's published per-task augmentation shares -- H2's comparator.

Every filter here is a pre-registration decision, fixed before any label
exists. AEI's task split has moved between releases, so the release itself is
pinned too: reading a later CSV silently changes what H2 was tested against.

`1p_api` is deliberately unreachable from this module. Its automation share is
ceiling-compressed (71% of tasks in the 90-100 band, 12% tied at exactly
100.00) and its month-to-month rank stability is correspondingly weaker
(rho ~0.81 against claude_ai's ~0.91), so it is a secondary comparison to be
run explicitly and caveated, never a default.
"""

import csv
from pathlib import Path

AEI_CSV = "aei_claude_ai_2026-06-26.csv"
PERIOD = "2026-05-01"
METRIC = "collaboration_bucket_augmentation_pct"
GEO_LEVEL = "global"
CATEGORY = "onet"
TASK_LEVEL = "0"

SOURCE_NOTE = (
    f"AEI sixth release {AEI_CSV}, source claude_ai, period {PERIOD}, "
    f"{GEO_LEVEL} geography, hierarchy_level {TASK_LEVEL} (O*NET Task), "
    f"metric {METRIC}"
)


def augmentation_shares(csv_path=AEI_CSV) -> dict[str, float]:
    """task_id -> published augmentation share, on the pre-registered slice."""
    shares: dict[str, float] = {}
    with Path(csv_path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if (
                row["category_name"] == CATEGORY
                and row["hierarchy_level"] == TASK_LEVEL
                and row["geo_level"] == GEO_LEVEL
                and row["date_start"] == PERIOD
                and row["metric_id"] == METRIC
            ):
                shares[row["node_external_id"]] = float(row["value"])
    return shares


def published_tasks(csv_path=AEI_CSV) -> set[str]:
    """The tasks AEI publishes a comparable share for."""
    return set(augmentation_shares(csv_path))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/h2/test_aei.py -v`
Expected: PASS, 4 tests.

- [ ] **Step 5: Commit**

```bash
git add src/h2/aei.py tests/h2/test_aei.py
git commit -m "Add the pre-registered AEI comparator slice"
```

---

### Task 6: Per-task shares from the label file

**Files:**
- Create: `src/h2/shares.py`, `tests/h2/test_shares.py`

**Interfaces:**
- Consumes: `h1.labels.bucket`, `h1.classifier.parse.PARSE_ERROR`.
- Produces: `h2.shares.load_labels(path) -> (header, dict[sample_id, label])`; `h2.shares.task_shares(labels, draw_records, quota=None) -> dict[task_id, TaskShare]`, where `TaskShare` is a dataclass with fields `task_id`, `share`, `n_bucketed`, `n_none`, `n_parse_error`, `n_total`.

- [ ] **Step 1: Write the failing tests**

Create `tests/h2/test_shares.py`:

```python
from h2.shares import task_shares


def _draw(task, n, start=0):
    return [
        {"sample_id": f"{task}-{i}", "primary_task_id": task, "task_rank": i,
         "n_turns": 2}
        for i in range(start, start + n)
    ]


def test_share_is_augmentation_over_the_non_none_denominator():
    draw = _draw("A", 4)
    labels = {
        "A-0": "Learning",        # augmentation
        "A-1": "Validation",      # augmentation
        "A-2": "Directive",       # automation
        "A-3": "None",            # excluded from the denominator
    }
    out = task_shares(labels, draw)["A"]
    assert out.share == 200 / 3
    assert out.n_bucketed == 3
    assert out.n_none == 1


def test_parse_errors_are_excluded_and_counted():
    draw = _draw("A", 3)
    labels = {"A-0": "Learning", "A-1": "Directive", "A-2": "parse_error"}
    out = task_shares(labels, draw)["A"]
    assert out.n_parse_error == 1
    assert out.n_bucketed == 2
    assert out.share == 50.0


def test_a_task_with_no_bucketable_label_has_no_share():
    draw = _draw("A", 2)
    labels = {"A-0": "None", "A-1": "None"}
    out = task_shares(labels, draw)["A"]
    assert out.share is None
    assert out.n_none == 2


def test_quota_truncates_each_task_to_its_first_k_by_rank():
    # The primary analysis is equal-quota k=25 across every task; this is how a
    # deeper draw is read down to it without redrawing.
    draw = _draw("A", 10)
    labels = {f"A-{i}": ("Learning" if i < 5 else "Directive") for i in range(10)}
    assert task_shares(labels, draw, quota=5)["A"].share == 100.0
    assert task_shares(labels, draw)["A"].share == 50.0


def test_missing_labels_are_not_counted_as_anything():
    draw = _draw("A", 3)
    labels = {"A-0": "Learning", "A-1": "Directive"}
    out = task_shares(labels, draw)["A"]
    assert out.n_total == 3
    assert out.n_bucketed == 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/h2/test_shares.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h2.shares'`

- [ ] **Step 3: Implement**

Create `src/h2/shares.py`:

```python
"""Per-task augmentation share, built to match AEI's construction exactly.

Verified against all 2,691 published tasks: AEI's six pattern percentages sum
to 100 (max deviation 0.020), its two buckets sum to 100 (max deviation 0.010),
and (directive + feedback_loop) renormalised over the non-`None` conversations
reproduces the published automation share with a mean residual of 0.000 and a
maximum absolute residual of 0.077.

So `None` leaves the denominator and stays in the data. Dropping it at import
would restrict the measure to the classifier's confident cases; leaving it in
the denominator would compare a six-way share against AEI's five-way one.
`h1.labels.bucket` already encodes the mapping and is reused rather than
restated.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from h1.classifier.parse import PARSE_ERROR
from h1.labels import NONE, bucket


@dataclass(frozen=True)
class TaskShare:
    task_id: str
    share: float | None
    n_bucketed: int
    n_none: int
    n_parse_error: int
    n_total: int


def load_labels(path) -> tuple[dict, dict[str, str]]:
    """A classifier label file to (header, {sample_id: label})."""
    lines = [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    header, records = lines[0], lines[1:]
    if header.get("record_type") != "header":
        raise ValueError(f"{path}: first line is not a header record")
    return header, {r["sample_id"]: r["label"] for r in records}


def task_shares(
    labels: dict[str, str], draw_records: list[dict], quota: int | None = None
) -> dict[str, TaskShare]:
    """Augmentation share per task, optionally read down to the first `quota`.

    `quota` truncates by `task_rank`, not by list position, so the result does
    not depend on how the caller ordered the records.
    """
    by_task: dict[str, list[dict]] = {}
    for record in draw_records:
        if quota is not None and record["task_rank"] >= quota:
            continue
        by_task.setdefault(record["primary_task_id"], []).append(record)

    out: dict[str, TaskShare] = {}
    for task_id, records in by_task.items():
        aug = auto = n_none = n_err = 0
        for record in records:
            label = labels.get(record["sample_id"])
            if label is None:
                continue
            if label == PARSE_ERROR:
                n_err += 1
                continue
            if label == NONE:
                n_none += 1
                continue
            if bucket(label) == "augmentation":
                aug += 1
            else:
                auto += 1
        n_bucketed = aug + auto
        out[task_id] = TaskShare(
            task_id=task_id,
            share=(100.0 * aug / n_bucketed) if n_bucketed else None,
            n_bucketed=n_bucketed,
            n_none=n_none,
            n_parse_error=n_err,
            n_total=len(records),
        )
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/h2/test_shares.py -v`
Expected: PASS, 5 tests.

- [ ] **Step 5: Commit**

```bash
git add src/h2/shares.py tests/h2/test_shares.py
git commit -m "Compute per-task augmentation shares on AEI's denominator"
```

---

### Task 7: The statistics

**Files:**
- Create: `src/h2/stats.py`, `tests/h2/test_stats.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `h2.stats.spearman(pairs) -> float`; `h2.stats.bootstrap_ci(pairs, n=2000, seed=…) -> (lo, hi)`; `h2.stats.split_half_reliability(halves) -> float`; `h2.stats.spearman_brown(r, factor=2.0) -> float`; `h2.stats.attenuation_corrected(rho, reliability) -> float`. `pairs` is a `list[tuple[float, float]]`; `halves` likewise.

- [ ] **Step 1: Write the failing tests**

Create `tests/h2/test_stats.py`:

```python
import pytest

from h2.stats import (
    attenuation_corrected,
    bootstrap_ci,
    spearman,
    spearman_brown,
    split_half_reliability,
)


def test_spearman_is_one_for_a_monotone_relationship():
    assert spearman([(1, 10), (2, 20), (3, 30)]) == pytest.approx(1.0)


def test_spearman_is_minus_one_when_reversed():
    assert spearman([(1, 30), (2, 20), (3, 10)]) == pytest.approx(-1.0)


def test_spearman_ignores_the_scale_of_either_side():
    a = spearman([(1, 10), (2, 20), (3, 30), (4, 41)])
    b = spearman([(100, 1), (200, 2), (300, 3), (400, 4.1)])
    assert a == pytest.approx(b)


def test_spearman_averages_tied_ranks():
    # Ties are not incidental here: AEI's published shares are rounded to two
    # decimals, so exact ties are expected and must not shift the ranking.
    assert spearman([(1, 5), (2, 5), (3, 9)]) == pytest.approx(0.8660254, abs=1e-6)


def test_spearman_needs_at_least_two_pairs():
    with pytest.raises(ValueError):
        spearman([(1, 2)])


def test_bootstrap_ci_brackets_the_point_estimate():
    pairs = [(i, i + (i % 3)) for i in range(40)]
    lo, hi = bootstrap_ci(pairs, n=500, seed=1)
    assert lo <= spearman(pairs) <= hi


def test_bootstrap_ci_is_reproducible():
    pairs = [(i, i + (i % 3)) for i in range(40)]
    assert bootstrap_ci(pairs, n=200, seed=7) == bootstrap_ci(pairs, n=200, seed=7)


def test_spearman_brown_steps_a_half_length_correlation_up():
    assert spearman_brown(0.5) == pytest.approx(2 / 3)
    assert spearman_brown(1.0) == pytest.approx(1.0)


def test_split_half_reliability_is_the_stepped_up_half_correlation():
    halves = [(10.0, 12.0), (20.0, 19.0), (30.0, 33.0), (40.0, 38.0)]
    assert split_half_reliability(halves) == pytest.approx(
        spearman_brown(spearman(halves))
    )


def test_attenuation_correction_divides_by_the_root_of_reliability():
    assert attenuation_corrected(0.6, 0.9) == pytest.approx(0.6 / 0.9**0.5)


def test_attenuation_correction_refuses_a_non_positive_reliability():
    # A reliability at or below zero means the instrument measured nothing;
    # dividing by it would manufacture a correlation out of noise.
    with pytest.raises(ValueError):
        attenuation_corrected(0.6, 0.0)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/h2/test_stats.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h2.stats'`

- [ ] **Step 3: Implement**

Create `src/h2/stats.py`:

```python
"""Rank correlation, its bootstrap interval, and the reliability correction.

Hand-rolled rather than pulled from scipy, which is not a dependency of this
project and would be a large one to add for four functions. Tie handling is
average-rank, which matters: AEI publishes shares rounded to two decimals, so
exact ties are common rather than pathological.
"""

import math
import random


def _average_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _pearson(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0 or dy == 0:
        raise ValueError("a side has zero variance; rank correlation is undefined")
    return num / (dx * dy)


def spearman(pairs: list[tuple[float, float]]) -> float:
    """Spearman's rho, with average ranks for ties."""
    if len(pairs) < 2:
        raise ValueError("need at least two pairs")
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    return _pearson(_average_ranks(xs), _average_ranks(ys))


def bootstrap_ci(
    pairs: list[tuple[float, float]],
    n: int = 2000,
    seed: int = 20260810,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Percentile bootstrap interval, resampling tasks (not conversations).

    The task is the unit of analysis, so the task is the unit resampled.
    Resampling conversations would treat a task's share as certain and
    understate the interval.
    """
    rng = random.Random(seed)
    k = len(pairs)
    estimates = []
    for _ in range(n):
        sample = [pairs[rng.randrange(k)] for _ in range(k)]
        try:
            estimates.append(spearman(sample))
        except ValueError:
            continue
    if not estimates:
        raise ValueError("every bootstrap resample was degenerate")
    estimates.sort()
    lo = estimates[int((alpha / 2) * len(estimates))]
    hi = estimates[min(int((1 - alpha / 2) * len(estimates)), len(estimates) - 1)]
    return lo, hi


def spearman_brown(r: float, factor: float = 2.0) -> float:
    """Step a correlation up from half-length to full-length."""
    return factor * r / (1 + (factor - 1) * r)


def split_half_reliability(halves: list[tuple[float, float]]) -> float:
    """Reliability of the per-task share, from its two half-depth estimates."""
    return spearman_brown(spearman(halves))


def attenuation_corrected(rho: float, reliability: float) -> float:
    """Disattenuate an observed rho for measurement error on our side only.

    AEI publishes no per-task n, so their side's sampling error cannot be
    estimated and is not corrected for. The result is therefore a partial
    correction and an upper bound on how much of the gap is our noise.
    """
    if reliability <= 0:
        raise ValueError(f"reliability must be positive, got {reliability}")
    return rho / math.sqrt(reliability)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/h2/test_stats.py -v`
Expected: PASS, 11 tests.

- [ ] **Step 5: Commit**

```bash
git add src/h2/stats.py tests/h2/test_stats.py
git commit -m "Add rank correlation, bootstrap CI, and the reliability correction"
```

---

### Task 8: The analysis and its CLI

**Files:**
- Create: `src/h2/analysis.py`, `src/h2/cli.py`, `tests/h2/test_analysis.py`
- Modify: `pyproject.toml` (`[project.scripts]`)

**Interfaces:**
- Consumes: `h2.aei.augmentation_shares`, `h2.shares.task_shares`, `h2.shares.load_labels`, `h2.stats.*`, `h1.classifier.dataset.load_draw`.
- Produces: `h2.analysis.primary(labels, draw_records, comparator, quota) -> dict`; `h2.analysis.ceiling(labels, draw_records, quota) -> dict`; `h2.analysis.turn_count_profile(labels, draw_records) -> dict`; console script `h2-analyze`.

- [ ] **Step 1: Write the failing tests**

Create `tests/h2/test_analysis.py`:

```python
import pytest

from h2.analysis import ceiling, primary, turn_count_profile


def _draw(tasks, per_task, turns=2):
    return [
        {"sample_id": f"{t}-{i}", "primary_task_id": t, "task_rank": i,
         "n_turns": turns}
        for t in tasks
        for i in range(per_task)
    ]


def _labels(draw, fn):
    return {r["sample_id"]: fn(r) for r in draw}


def test_primary_reports_rho_over_the_tasks_present_on_both_sides():
    draw = _draw(["A", "B", "C"], 4)
    # A all augmentation, B half, C all automation.
    plan = {"A": "Learning", "B": None, "C": "Directive"}
    labels = _labels(
        draw,
        lambda r: plan[r["primary_task_id"]]
        or ("Learning" if r["task_rank"] < 2 else "Directive"),
    )
    comparator = {"A": 90.0, "B": 50.0, "C": 10.0, "UNSEEN": 70.0}
    out = primary(labels, draw, comparator, quota=4)
    assert out["n_tasks"] == 3
    assert out["rho"] == pytest.approx(1.0)
    assert "UNSEEN" not in out["per_task"]


def test_primary_drops_tasks_with_no_computable_share():
    draw = _draw(["A", "B"], 2)
    labels = _labels(
        draw, lambda r: "None" if r["primary_task_id"] == "B" else "Learning"
    )
    out = primary(labels, draw, {"A": 90.0, "B": 50.0}, quota=2)
    assert out["n_tasks"] == 1
    assert out["dropped_no_share"] == ["B"]


def test_primary_honours_the_quota():
    draw = _draw(["A", "B"], 10)
    labels = _labels(
        draw, lambda r: "Learning" if r["task_rank"] < 5 else "Directive"
    )
    out = primary(labels, draw, {"A": 90.0, "B": 50.0}, quota=5)
    assert out["per_task"]["A"]["share"] == pytest.approx(100.0)


def test_ceiling_splits_each_task_by_rank_parity():
    draw = _draw(["A", "B", "C", "D"], 4)
    labels = _labels(
        draw, lambda r: "Learning" if r["primary_task_id"] in ("A", "B") else "Directive"
    )
    out = ceiling(labels, draw, quota=4)
    assert out["n_tasks"] == 4
    assert out["reliability"] == pytest.approx(1.0)


def test_turn_count_profile_buckets_and_counts():
    draw = (
        _draw(["A"], 2, turns=1)
        + _draw(["B"], 2, turns=3)
        + _draw(["C"], 2, turns=20)
    )
    labels = _labels(draw, lambda r: "Learning")
    out = turn_count_profile(labels, draw)
    assert out["1"]["n"] == 2
    assert out["2-3"]["n"] == 2
    assert out["11+"]["n"] == 2
    assert out["11+"]["augmentation_share"] == pytest.approx(100.0)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/h2/test_analysis.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h2.analysis'`

- [ ] **Step 3: Implement**

Create `src/h2/analysis.py`:

```python
"""The H2 test: rank correlation of per-task augmentation share against AEI.

`h1.analysis` is not reused. It compares label sources conversation by
conversation (Cohen's kappa) against the SQLite store; H2's unit is the task,
its statistic is a rank correlation between aggregate shares, and its inputs
are files. Different unit, different statistic, different source.
"""

from h1.classifier.parse import PARSE_ERROR
from h1.labels import NONE, bucket
from h2.stats import (
    attenuation_corrected,
    bootstrap_ci,
    spearman,
    split_half_reliability,
)
from h2.shares import task_shares

# Matching scripts/compare_judges.py and h1.classifier.report, so the confound
# profile can be read beside the parse-error and disagreement profiles instead
# of inventing a second bucketing of the same axis.
BUCKETS = ((1, 1, "1"), (2, 3, "2-3"), (4, 10, "4-10"), (11, None, "11+"))


def bucket_of(n_turns: int) -> str:
    for low, high, name in BUCKETS:
        if n_turns >= low and (high is None or n_turns <= high):
            return name
    return "?"


def primary(
    labels: dict[str, str],
    draw_records: list[dict],
    comparator: dict[str, float],
    quota: int | None = None,
) -> dict:
    """Spearman between our per-task share and AEI's, over the shared tasks."""
    ours = task_shares(labels, draw_records, quota=quota)
    dropped = sorted(t for t, s in ours.items() if s.share is None)
    pairs = []
    per_task = {}
    for task_id, share in sorted(ours.items()):
        if share.share is None or task_id not in comparator:
            continue
        pairs.append((share.share, comparator[task_id]))
        per_task[task_id] = {
            "share": share.share,
            "aei_share": comparator[task_id],
            "n_bucketed": share.n_bucketed,
            "n_none": share.n_none,
            "n_parse_error": share.n_parse_error,
        }
    rho = spearman(pairs)
    lo, hi = bootstrap_ci(pairs)
    return {
        "n_tasks": len(pairs),
        "quota": quota,
        "rho": rho,
        "ci95": [lo, hi],
        "dropped_no_share": dropped,
        "dropped_not_published": sorted(
            t for t in ours if t not in comparator
        ),
        "per_task": per_task,
    }


def ceiling(
    labels: dict[str, str], draw_records: list[dict], quota: int | None = None
) -> dict:
    """Split-half reliability of our own per-task share.

    Halves are taken by rank parity rather than by a contiguous split, so both
    halves are drawn from the same part of each task's shuffled pool. A
    contiguous split would put every low rank in one half, which is only
    harmless because the pool was already shuffled -- parity does not depend on
    that being true.
    """
    even = [r for r in draw_records if r["task_rank"] % 2 == 0]
    odd = [r for r in draw_records if r["task_rank"] % 2 == 1]
    a = task_shares(labels, even, quota=quota)
    b = task_shares(labels, odd, quota=quota)
    halves = [
        (a[t].share, b[t].share)
        for t in sorted(set(a) & set(b))
        if a[t].share is not None and b[t].share is not None
    ]
    reliability = split_half_reliability(halves)
    return {
        "n_tasks": len(halves),
        "half_correlation": spearman(halves),
        "reliability": reliability,
    }


def turn_count_profile(labels: dict[str, str], draw_records: list[dict]) -> dict:
    """Augmentation share within each turn-count bucket.

    If the share tracks turn count closely, a high rho is evidence about
    conversation length rather than about collaboration pattern. Counts are
    reported alongside rates because the H2 frame is shallower than H1's on
    this axis (1.61 mean turns against 2.2), so the 11+ bucket is thin exactly
    where Task Iteration and Feedback Loop live.
    """
    out = {name: {"n": 0, "aug": 0, "auto": 0, "none": 0, "parse_error": 0}
           for _, _, name in BUCKETS}
    for record in draw_records:
        label = labels.get(record["sample_id"])
        if label is None:
            continue
        cell = out[bucket_of(record["n_turns"])]
        cell["n"] += 1
        if label == PARSE_ERROR:
            cell["parse_error"] += 1
        elif label == NONE:
            cell["none"] += 1
        elif bucket(label) == "augmentation":
            cell["aug"] += 1
        else:
            cell["auto"] += 1
    for cell in out.values():
        denom = cell["aug"] + cell["auto"]
        cell["augmentation_share"] = (100.0 * cell["aug"] / denom) if denom else None
    return out


def report(
    labels: dict[str, str],
    draw_records: list[dict],
    comparator: dict[str, float],
    quota: int | None = None,
) -> dict:
    """Primary test, ceiling, corrected rho, and the confound profile."""
    head = primary(labels, draw_records, comparator, quota=quota)
    ceil = ceiling(labels, draw_records, quota=quota)
    head["ceiling"] = ceil
    head["rho_corrected"] = attenuation_corrected(head["rho"], ceil["reliability"])
    head["turn_count_profile"] = turn_count_profile(labels, draw_records)
    return head
```

Create `src/h2/cli.py`:

```python
"""`h2-analyze`: the H2 test, from a label file and the frozen draw."""

import argparse
import json
from pathlib import Path

from h1.classifier.dataset import load_draw
from h2.aei import AEI_CSV, SOURCE_NOTE, augmentation_shares
from h2.analysis import report
from h2.draw import FLOOR


def cli(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the H2 rank-correlation test.")
    ap.add_argument("--labels", required=True, help="classifier label jsonl")
    ap.add_argument("--sample", default="out/h2_sample.jsonl", help="the frozen draw")
    ap.add_argument("--aei-csv", default=AEI_CSV)
    ap.add_argument(
        "--quota",
        type=int,
        default=FLOOR,
        help="equal-quota depth per task; the pre-registered primary is the floor",
    )
    ap.add_argument("--out", default=None, help="write JSON here as well as stdout")
    args = ap.parse_args(argv)

    from h2.shares import load_labels

    _, labels = load_labels(args.labels)
    # expected_sha256=None: the draw's own hash is recorded in the label file's
    # header, and h1-classify has already checked it. Re-pinning it here would
    # hard-code H2's digest into a second place.
    _, records = load_draw(args.sample, expected_sha256=None)
    comparator = augmentation_shares(args.aei_csv)

    result = report(labels, records, comparator, quota=args.quota)
    result["comparator"] = SOURCE_NOTE
    text = json.dumps(result, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
```

In `pyproject.toml`, add under `[project.scripts]`:

```toml
h2-analyze = "h2.cli:cli"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/h2 -q && uv run pytest -q`
Expected: PASS, including every pre-existing H1 test.

- [ ] **Step 5: Commit**

```bash
git add src/h2/analysis.py src/h2/cli.py tests/h2/test_analysis.py pyproject.toml
git commit -m "Add the H2 rank-correlation test, ceiling, and confound profile"
```

---

### Task 9: The runbook

Operational counterpart to `classifier-runbook.md`. Written last so it describes what was built, not what was planned.

**Files:**
- Create: `docs/superpowers/notes/h2-runbook.md`

- [ ] **Step 1: Write the runbook**

Create `docs/superpowers/notes/h2-runbook.md` covering, in this order:

1. **Pre-flight.** `uv sync`; confirm `prompt_version()` is `ee587f1ca019`; confirm `OPENROUTER_API_KEY` is exported and `openrouter.ai` is reachable; confirm `aei_claude_ai_2026-06-26.csv` is present.
2. **Draw.** The exact `uv run h2-draw --oei-dir <snapshot> --out out/h2_sample.jsonl` command; note the frame pass takes ~5 minutes over 17 GB; record the printed header and `shasum -a 256 out/h2_sample.jsonl`; state that the draw is immutable and the sampler refuses to overwrite.
3. **Expected shape.** ~491 tasks, ~22,441 conversations. A materially different count means the frame or the AEI slice changed and must be explained before proceeding.
4. **Smoke test.** `uv run h1-classify --sample out/h2_sample.jsonl --out /tmp/smoke.jsonl --model mockllm/model --threshold 1.0 --no-verify-hash`, with the existing runbook's caveat that `mockllm` needs network for `tiktoken`.
5. **The run.** The full `h1-classify` command with `--expect-sha256 <draw hash>` and `--model-arg 'provider={"order":["OpenAI"],"allow_fallbacks":false}'`. State that `--expect-sha256` is mandatory here and `--no-verify-hash` is not an acceptable substitute.
6. **Cost and runtime.** ~$9 at $0.10/$0.60 per 1M; ~1 hour is a floor, not an estimate, because rate limits bite before 22,441. There is no resume: a death partway costs the whole run. Never cost a run from its `.eval` log — read the OpenRouter dashboard.
7. **Sensitivity judge.** The same command against `gpt-5.6-terra`, then `uv run python scripts/compare_judges.py` over the two label files and the draw.
8. **Analysis.** `uv run h2-analyze --labels <file> --out out/h2_results.json`, and what each reported number means.
9. **What must never happen.** Do not import H2 labels into `out/ratings.sqlite` — the importer refuses them by design (`import_labels.py:159-167`), and that refusal is correct. Do not edit the prompt asset. Do not change the floor after seeing rho.

- [ ] **Step 2: Verify every command in it runs**

Run each command in the runbook that does not spend money (`--help` for the two new scripts, the smoke test, `pytest`). Fix any that are wrong.

- [ ] **Step 3: Commit**

```bash
git add docs/superpowers/notes/h2-runbook.md
git commit -m "Add the H2 runbook"
```

---

## Self-Review

**Spec coverage.** §3 architecture → Tasks 2, 4, 8 (and the no-SQLite rule is enforced by the existing importer, verified in Task 9 step 1 item 9). §4 comparator → Task 5. §5 frame → Task 2. §6 draw incl. floor/cap/seed/round-robin/nesting → Tasks 3, 4. §6.3 `sample_id`, header, immutability → Task 4. §7 classification run → Task 1 (the `--expect-sha256` prerequisite) and Task 9. §8 statistic and `None` handling → Task 6. §9.1 primary → Task 8. §9.2 ceiling → Tasks 7, 8. §9.3 sensitivities → Task 8 (`--quota`) and Task 9 step 7 (second judge via the existing script). §9.4 confound → Task 8. §9.5 applied result → **gap, addressed below.** §10 pre-registration → constants in Tasks 3 and 5. §11–12 are prose, no code.

**Gap found and closed:** §9.5's applied result (per-task percentage-point differences, median absolute and 90th percentile) had no task. It is one function over data `primary()` already assembles. Add to Task 8, Step 3, in `src/h2/analysis.py`, and call it from `report()`:

```python
def level_differences(per_task: dict) -> dict:
    """Per-task level gaps in percentage points, reported apart from rho.

    H2 is a claim about ordering. A large level gap beside a high rho is a
    coherent result, so these never enter the correlation and are never used to
    rescale either side.
    """
    diffs = sorted(abs(v["share"] - v["aei_share"]) for v in per_task.values())
    if not diffs:
        return {"n": 0, "median_abs_pp": None, "p90_abs_pp": None}
    return {
        "n": len(diffs),
        "median_abs_pp": diffs[len(diffs) // 2],
        "p90_abs_pp": diffs[int(0.9 * (len(diffs) - 1))],
        "mean_signed_pp": sum(
            v["share"] - v["aei_share"] for v in per_task.values()
        ) / len(diffs),
    }
```

with `head["level_differences"] = level_differences(head["per_task"])` in `report()`, and this test in `tests/h2/test_analysis.py`:

```python
def test_level_differences_are_reported_apart_from_rho():
    from h2.analysis import level_differences

    per_task = {
        "A": {"share": 90.0, "aei_share": 80.0},
        "B": {"share": 50.0, "aei_share": 45.0},
        "C": {"share": 10.0, "aei_share": 40.0},
    }
    out = level_differences(per_task)
    assert out["median_abs_pp"] == pytest.approx(10.0)
    assert out["n"] == 3
```

**Placeholder scan.** No TBDs, no "add error handling", no "similar to Task N". Every code step carries runnable code.

**Type consistency.** `task_rank` is written by `h2.draw.draw` (Task 3) and read by `h2.shares.task_shares` and `h2.analysis.ceiling` (Tasks 6, 8) — consistent. `primary_task_id` is written by `h2.frame.build_task_rows` (Task 2) and read in Tasks 3, 6, 8 — consistent. `TaskShare.share` is `float | None` throughout, and every consumer filters `None` before use. `bucket_of` in `h2.analysis` shadows the name `bucket` imported from `h1.labels`; they are different functions and both are used in `turn_count_profile`, so the distinct names are load-bearing, not accidental.
