# H1 Human Rating Harness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a stratified sampler over the Open Economic Index corpus and a local two-rater annotation harness, producing human collaboration-pattern labels for H1 of the AEI transfer study.

**Architecture:** Three components joined by files, not imports. An offline sampler reads the OEI parquet and writes one frozen, hashed `sample.jsonl`. A FastAPI + SQLite harness loads that file and serves transcripts to two raters on one machine, recording append-only judgments. An export/analysis module reads the SQLite and emits a tidy CSV, an Inspect-compatible dataset, and inter-rater agreement statistics.

**Tech Stack:** Python 3.12, uv, pytest, FastAPI, Jinja2, SQLite (stdlib `sqlite3`), pandas + pyarrow, markdown-it-py.

**Spec:** `docs/superpowers/specs/2026-08-05-h1-human-rating-harness-design.md`

## Global Constraints

- **Package root is `src/h1/`.** Tests live in `tests/`, mirroring module names.
- **All commands run through uv:** `uv run pytest`, `uv run python -m h1.sampler`, `uv run uvicorn h1.app:app`.
- **The six permitted answers are exactly:** `Directive`, `Feedback Loop`, `Task Iteration`, `Learning`, `Validation`, `None`. Exact strings, exact capitalisation, including the space in `Feedback Loop`. These are the classifier's own output values; any renaming breaks comparability. Defined once as `h1.labels.LABELS` and imported everywhere.
- **`None` is a permitted answer, not a sixth collaboration pattern.** It is presented separately in the UI and reported separately in analysis.
- **Confidence values are exactly:** `low`, `medium`, `high`. Phase 1 only. Phase 2 records no confidence.
- **Never truncate, filter, or exclude conversations by length, toxicity, or redaction status.** The study tests whether turn count alone recovers the label; any length-correlated exclusion biases the result.
- **`sample.jsonl` is immutable once written.** The sampler refuses to overwrite an existing output path.
- **Blinding is enforced server-side.** In phase 1 the classifier label must never be serialised into an HTTP response. Not hidden with CSS, not present in the DOM.
- **Harness version string** is `h1.__version__`, stamped on every judgment row.
- **Fixed RNG seed** `20260805`, recorded in the sample file header.

---

## Prerequisite: Data acquisition (run before Task 3)

**DONE — OEI corpus.** Already downloaded to the HuggingFace cache:

```
/Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad
```

41 parquet shards, **18 GB on disk**, ~40.8k rows each. Do not copy it into the repo; pass this path as `--oei-dir`. Verified readable.

**STILL NEEDED — O\*NET tables.** Requires network, and may not run inside the agent sandbox. If it fails with a network error, hand it to the user to run with the `!` prefix in Claude Code.

```bash
git clone --depth 1 https://github.com/UMich-FATML/open-econ-index.git /tmp/oei-repo
mkdir -p data && cp -r /tmp/oei-repo/onet_db data/onet
```

From `data/onet` the plan uses three files. If the OEI vendored copy is missing any of them, download the O\*NET 30.1 text release from <https://www.onetcenter.org/database.html> instead:

- `Task Statements.txt` — columns include `O*NET-SOC Code`, `Task ID`, `Task`
- `Tasks to DWAs.txt` — columns include `Task ID`, `DWA ID`
- `Content Model Reference.txt` — columns `Element ID`, `Element Name`, `Description`

`data/` is gitignored in Task 1.

### Verified facts about the OEI corpus

Measured directly, and the tasks below depend on them:

- **`matched_tasks_filtered` is `list<struct<task_id: string, task_text: string>>`** — not bare IDs and not bare statements. Both are present per entry. `task_id` values look like `'7810'`, which is the O\*NET Task ID form.
- **List lengths observed: 0 to 3.** Roughly 30% of conversations carry at least one matched task, so the usable frame is on the order of 500k rows, not 1.67M. Ample for 8 per GWA.
- **Column sizes are wildly uneven.** `conversation.list.element.content` is ~219 MB per shard compressed; every column the sampling frame needs totals ~6 MB in memory per shard. Reading all 41 shards whole would attempt roughly 18 GB. **Never read the full table.** Task 6 uses a two-pass design for this reason.
- **A `conversation` element is a fat struct** carrying `hashed_ip`, `header.user-agent`, `openai_id`, per-turn `usage`, and per-turn moderation alongside `role` and `content`. Only `role` and `content` are projected: the classifier prompt receives exactly those, and pulling the rest would bloat the SQLite and copy IP and user-agent hashes into the rating store for no purpose.
- **`turn` is the count of *user* turns** (1–147), while the `conversation` list holds user and assistant messages interleaved (2–294). `n_turns` in this plan means the `turn` column. Keep that straight when testing whether turn count recovers the label.

---

## File Structure

| Path | Responsibility |
| :-- | :-- |
| `pyproject.toml` | uv project, deps, pytest config |
| `.gitignore` | excludes `data/`, `*.sqlite`, `.venv/`, caches |
| `src/h1/__init__.py` | `__version__` |
| `src/h1/labels.py` | the six answer strings, bucket mapping, confidence values |
| `src/h1/onet.py` | element-ID parsing, task→GWA crosswalk |
| `src/h1/sampler.py` | stratified draw, `draw_order`, CLI |
| `src/h1/db.py` | SQLite schema, connection, sample loading |
| `src/h1/app.py` | FastAPI routes |
| `src/h1/templates/` | `rate.html`, `done.html` |
| `src/h1/static/style.css` | two-pane layout |
| `src/h1/export.py` | `ratings.csv`, `inspect_dataset.jsonl` |
| `src/h1/analysis.py` | agreement, kappa, bucket split, `None` rates |
| `tests/` | one test module per source module |

---

### Task 1: Project scaffolding and the label vocabulary

Sets up the repo so every later task has a working test cycle, and locks the six answer strings in one place.

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `src/h1/__init__.py`, `src/h1/labels.py`, `tests/__init__.py`
- Test: `tests/test_labels.py`

**Note:** `tests/__init__.py` must exist and be empty. Later test modules import shared fixture helpers via `from tests.test_db import _sample_file`, which needs `tests` to be a package.

**Interfaces:**
- Consumes: nothing
- Produces: `h1.__version__: str`; `h1.labels.LABELS: tuple[str, ...]`, `h1.labels.PATTERNS: tuple[str, ...]`, `h1.labels.NONE: str`, `h1.labels.CONFIDENCES: tuple[str, ...]`, `h1.labels.bucket(label: str) -> str`

- [ ] **Step 1: Create the branch**

```bash
git checkout -b h1-rating-harness
```

- [ ] **Step 2: Write `pyproject.toml`**

```toml
[project]
name = "h1"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115",
    "uvicorn>=0.32",
    "jinja2>=3.1",
    "python-multipart>=0.0.12",
    "markdown-it-py>=3.0",
    "pandas>=2.2",
    "pyarrow>=18.0",
    "huggingface-hub>=0.26",
]

[dependency-groups]
dev = ["pytest>=8.3", "httpx>=0.27"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/h1"]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
```

- [ ] **Step 3: Write `.gitignore`**

```gitignore
data/
*.sqlite
*.sqlite-journal
.venv/
__pycache__/
*.pyc
.pytest_cache/
out/
.superpowers/
.claude/settings.local.json
.claude/worktrees/
```

- [ ] **Step 4: Write the failing test**

`tests/test_labels.py`:

```python
import pytest

from h1.labels import CONFIDENCES, LABELS, NONE, PATTERNS, bucket


def test_labels_are_the_exact_classifier_output_strings():
    assert LABELS == (
        "Directive",
        "Feedback Loop",
        "Task Iteration",
        "Learning",
        "Validation",
        "None",
    )


def test_none_is_not_a_collaboration_pattern():
    assert NONE == "None"
    assert NONE not in PATTERNS
    assert len(PATTERNS) == 5
    assert set(PATTERNS) | {NONE} == set(LABELS)


def test_bucket_maps_patterns_to_automation_and_augmentation():
    assert bucket("Directive") == "automation"
    assert bucket("Feedback Loop") == "automation"
    assert bucket("Task Iteration") == "augmentation"
    assert bucket("Learning") == "augmentation"
    assert bucket("Validation") == "augmentation"


def test_bucket_reports_none_separately():
    assert bucket("None") == "none"


def test_bucket_rejects_unknown_labels():
    with pytest.raises(ValueError):
        bucket("Directive ")


def test_confidences():
    assert CONFIDENCES == ("low", "medium", "high")
```

- [ ] **Step 5: Run the test to verify it fails**

Run: `uv run pytest tests/test_labels.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.labels'`

- [ ] **Step 6: Write `src/h1/__init__.py`, `tests/__init__.py` and `src/h1/labels.py`**

`src/h1/__init__.py`:

```python
__version__ = "0.1.0"
```

`tests/__init__.py`: empty file.

```bash
touch tests/__init__.py
```

`src/h1/labels.py`:

```python
"""The classifier's permitted answers, verbatim.

These strings are the AEI collaboration-pattern classifier's own output
values. Renaming any of them breaks comparability with AEI's published
aggregates, so they are defined once here and imported everywhere.
"""

PATTERNS = (
    "Directive",
    "Feedback Loop",
    "Task Iteration",
    "Learning",
    "Validation",
)

NONE = "None"

LABELS = PATTERNS + (NONE,)

CONFIDENCES = ("low", "medium", "high")

_AUTOMATION = frozenset({"Directive", "Feedback Loop"})
_AUGMENTATION = frozenset({"Task Iteration", "Learning", "Validation"})


def bucket(label: str) -> str:
    """Collapse a label to automation / augmentation / none."""
    if label in _AUTOMATION:
        return "automation"
    if label in _AUGMENTATION:
        return "augmentation"
    if label == NONE:
        return "none"
    raise ValueError(f"not a permitted label: {label!r}")
```

- [ ] **Step 7: Run the test to verify it passes**

Run: `uv run pytest tests/test_labels.py -v`
Expected: PASS, 6 tests

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml .gitignore uv.lock src/h1/__init__.py src/h1/labels.py tests/__init__.py tests/test_labels.py
git commit -m "feat: scaffold h1 package and lock the label vocabulary"
```

---

### Task 2: O\*NET element-ID parsing

Pure string work, no I/O. Derives a GWA identifier from a DWA identifier by prefix.

**Files:**
- Create: `src/h1/onet.py`
- Test: `tests/test_onet.py`

**Interfaces:**
- Consumes: nothing
- Produces: `h1.onet.gwa_id_from_dwa(dwa_id: str) -> str`

**Background:** O\*NET work-activity element IDs are hierarchically encoded. `4.A.2.a.1.I01.D01` is a DWA; its IWA is `4.A.2.a.1.I01` and its GWA is `4.A.2.a.1`. The GWA is the first five dot-separated components. A well-formed DWA ID has exactly seven components, the sixth beginning `I` and the seventh beginning `D`.

- [ ] **Step 1: Write the failing test**

`tests/test_onet.py`:

```python
import pytest

from h1.onet import gwa_id_from_dwa


def test_gwa_is_the_five_component_prefix():
    assert gwa_id_from_dwa("4.A.2.a.1.I01.D01") == "4.A.2.a.1"
    assert gwa_id_from_dwa("4.A.1.a.1.I03.D12") == "4.A.1.a.1"


@pytest.mark.parametrize(
    "bad",
    [
        "4.A.2.a.1",          # a GWA, not a DWA
        "4.A.2.a.1.I01",      # an IWA, not a DWA
        "4.A.2.a.1.I01.D01.X",  # too many components
        "4.A.2.a.1.X01.D01",  # sixth component is not an IWA
        "4.A.2.a.1.I01.X01",  # seventh component is not a DWA
        "",
    ],
)
def test_malformed_ids_raise(bad):
    with pytest.raises(ValueError):
        gwa_id_from_dwa(bad)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_onet.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.onet'`

- [ ] **Step 3: Write `src/h1/onet.py`**

```python
"""O*NET crosswalk: task statements to Generalized Work Activities."""


def gwa_id_from_dwa(dwa_id: str) -> str:
    """Return the GWA element ID containing a DWA element ID.

    O*NET element IDs are hierarchical: the GWA is the five-component
    prefix of its DWA. Raises ValueError on anything not shaped like a DWA.
    """
    parts = dwa_id.split(".")
    if len(parts) != 7:
        raise ValueError(f"not a DWA element ID: {dwa_id!r}")
    if not parts[5].startswith("I") or not parts[6].startswith("D"):
        raise ValueError(f"not a DWA element ID: {dwa_id!r}")
    return ".".join(parts[:5])
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_onet.py -v`
Expected: PASS, 7 tests (one plain, six parametrised)

- [ ] **Step 5: Commit**

```bash
git add src/h1/onet.py tests/test_onet.py
git commit -m "feat: derive GWA element IDs from DWA element IDs"
```

---

### Task 3: Task-to-GWA crosswalk

Builds the lookup a task ID needs to become a stratum. Handles the case where one task spans several GWAs.

**Files:**
- Modify: `src/h1/onet.py`
- Test: `tests/test_onet.py`

**Interfaces:**
- Consumes: `h1.onet.gwa_id_from_dwa`
- Produces: `h1.onet.Crosswalk` dataclass with fields `task_to_gwa: dict[str, str]`, `gwa_names: dict[str, str]`, `task_statements: dict[str, str]`; and `h1.onet.load_crosswalk(onet_dir: Path) -> Crosswalk`

**Resolution rule for multi-GWA tasks:** a single O\*NET Task ID often maps to several DWAs, which may sit under different GWAs. Assign the task to the **most frequent GWA across its DWAs, ties broken by lowest GWA ID sorted as a string**. This is deterministic and applies no discretion at draw time.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_onet.py`:

```python
from pathlib import Path

from h1.onet import load_crosswalk


def _write_onet_fixture(root: Path) -> Path:
    d = root / "onet"
    d.mkdir()
    (d / "Task Statements.txt").write_text(
        "O*NET-SOC Code\tTask ID\tTask\n"
        "15-1252.00\t101\tDebug and fix software errors.\n"
        "15-1252.00\t102\tWrite marketing copy.\n"
        "29-1141.00\t103\tAdminister patient care.\n",
        encoding="utf-8",
    )
    (d / "Tasks to DWAs.txt").write_text(
        "O*NET-SOC Code\tTask ID\tDWA ID\n"
        # task 101: two DWAs under 4.A.3.b.1, one under 4.A.2.b.2 -> majority wins
        "15-1252.00\t101\t4.A.3.b.1.I05.D01\n"
        "15-1252.00\t101\t4.A.3.b.1.I05.D02\n"
        "15-1252.00\t101\t4.A.2.b.2.I01.D01\n"
        # task 102: one DWA under each -> tie, lowest GWA ID wins
        "15-1252.00\t102\t4.A.3.b.1.I05.D01\n"
        "15-1252.00\t102\t4.A.2.b.2.I01.D01\n"
        # task 103 has no DWA rows at all
        ,
        encoding="utf-8",
    )
    (d / "Content Model Reference.txt").write_text(
        "Element ID\tElement Name\tDescription\n"
        "4.A.3.b.1\tInteracting With Computers\tx\n"
        "4.A.2.b.2\tThinking Creatively\ty\n",
        encoding="utf-8",
    )
    return d


def test_crosswalk_assigns_task_to_majority_gwa(tmp_path):
    cw = load_crosswalk(_write_onet_fixture(tmp_path))
    assert cw.task_to_gwa["101"] == "4.A.3.b.1"


def test_crosswalk_breaks_ties_by_lowest_gwa_id(tmp_path):
    cw = load_crosswalk(_write_onet_fixture(tmp_path))
    assert cw.task_to_gwa["102"] == "4.A.2.b.2"


def test_tasks_without_dwas_are_absent_not_guessed(tmp_path):
    cw = load_crosswalk(_write_onet_fixture(tmp_path))
    assert "103" not in cw.task_to_gwa


def test_crosswalk_exposes_names_and_statements(tmp_path):
    cw = load_crosswalk(_write_onet_fixture(tmp_path))
    assert cw.gwa_names["4.A.3.b.1"] == "Interacting With Computers"
    assert cw.task_statements["101"] == "Debug and fix software errors."
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_onet.py -v`
Expected: FAIL with `ImportError: cannot import name 'load_crosswalk'`

- [ ] **Step 3: Add the crosswalk loader to `src/h1/onet.py`**

```python
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import pandas as pd


@dataclass(frozen=True)
class Crosswalk:
    task_to_gwa: dict[str, str]
    gwa_names: dict[str, str]
    task_statements: dict[str, str]


def load_crosswalk(onet_dir: Path) -> Crosswalk:
    """Build task-ID to GWA lookups from the O*NET text release.

    A task mapping to several GWAs is assigned its most frequent one, ties
    broken by lowest GWA ID. Tasks with no DWA rows are omitted rather than
    guessed at; callers report the resulting unmappable rate.
    """
    onet_dir = Path(onet_dir)
    statements = pd.read_csv(
        onet_dir / "Task Statements.txt", sep="\t", dtype=str, encoding="utf-8"
    )
    dwas = pd.read_csv(
        onet_dir / "Tasks to DWAs.txt", sep="\t", dtype=str, encoding="utf-8"
    )
    content = pd.read_csv(
        onet_dir / "Content Model Reference.txt", sep="\t", dtype=str, encoding="utf-8"
    )

    per_task: dict[str, list[str]] = defaultdict(list)
    for task_id, dwa_id in zip(dwas["Task ID"], dwas["DWA ID"]):
        per_task[task_id].append(gwa_id_from_dwa(dwa_id))

    task_to_gwa: dict[str, str] = {}
    for task_id, gwa_ids in per_task.items():
        counts = Counter(gwa_ids)
        best = max(counts.values())
        task_to_gwa[task_id] = min(g for g, n in counts.items() if n == best)

    gwa_names = dict(zip(content["Element ID"], content["Element Name"]))
    task_statements = dict(zip(statements["Task ID"], statements["Task"]))
    return Crosswalk(task_to_gwa, gwa_names, task_statements)
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_onet.py -v`
Expected: PASS, 11 tests

- [ ] **Step 5: Commit**

```bash
git add src/h1/onet.py tests/test_onet.py
git commit -m "feat: build O*NET task-to-GWA crosswalk with deterministic tie-breaking"
```

---

### Task 4: Measure the O\*NET join rate

An investigation task with a defined stop condition, per spec §4.2. It runs against real data and writes a findings note. **No production code ships from this task.**

The original open question — whether `matched_tasks_filtered` holds task IDs or task statements — is already answered: it holds structs containing both. What remains is quantitative: do those `task_id` values actually join to the O\*NET crosswalk, and at what rate?

**Files:**
- Create: `scripts/probe_oei.py`, `docs/superpowers/notes/2026-08-05-oei-format-findings.md`

**Interfaces:**
- Consumes: `h1.onet.load_crosswalk`
- Produces: a recorded join rate and a go/no-go decision for Task 6

- [ ] **Step 1: Write the probe script**

`scripts/probe_oei.py`:

```python
"""Measure how well OEI primary task IDs join to the O*NET crosswalk.

Reads only the cheap columns from a few shards. matched_tasks_filtered is a
list of {task_id, task_text} structs; the first entry is the primary task.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from h1.onet import load_crosswalk  # noqa: E402

CHEAP = ["conversation_hash", "matched_tasks_filtered"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--oei-dir", type=Path, required=True)
    ap.add_argument("--onet-dir", type=Path, default=Path("data/onet"))
    ap.add_argument("--shards", type=int, default=3, help="how many shards to probe")
    args = ap.parse_args()

    shards = sorted(args.oei_dir.rglob("*.parquet"))
    if not shards:
        raise SystemExit(f"no parquet under {args.oei_dir}")
    print(f"{len(shards)} shards available; probing {args.shards}")

    cw = load_crosswalk(args.onet_dir)
    print(f"crosswalk covers {len(cw.task_to_gwa)} task IDs across "
          f"{len(set(cw.task_to_gwa.values()))} GWAs")

    total = with_task = joined = 0
    lengths: Counter = Counter()
    unjoined_examples: list[str] = []
    gwa_hits: Counter = Counter()

    for shard in shards[: args.shards]:
        for batch in pq.ParquetFile(shard).iter_batches(batch_size=8192, columns=CHEAP):
            for matched in batch.column("matched_tasks_filtered").to_pylist():
                total += 1
                lengths[len(matched or [])] += 1
                if not matched:
                    continue
                with_task += 1
                task_id = str(matched[0]["task_id"])
                gwa = cw.task_to_gwa.get(task_id)
                if gwa is None:
                    if len(unjoined_examples) < 10:
                        unjoined_examples.append(task_id)
                else:
                    joined += 1
                    gwa_hits[gwa] += 1

    print(f"\nrows inspected:             {total}")
    print(f"with >=1 matched task:      {with_task} ({with_task / total:.1%})")
    print(f"primary task joins to GWA:  {joined} ({joined / max(with_task, 1):.1%})")
    print(f"matched-list lengths:       {dict(sorted(lengths.items()))}")
    print(f"distinct GWAs reached:      {len(gwa_hits)}")
    print(f"thinnest 5 GWAs (per {args.shards} shards): "
          f"{gwa_hits.most_common()[-5:]}")
    if unjoined_examples:
        print(f"example unjoined task_ids:  {unjoined_examples}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run the probe**

```bash
uv run python scripts/probe_oei.py \
  --oei-dir /Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad
```

If it fails on missing O\*NET files, the acquisition prerequisite is incomplete — do that first. Expect roughly 8 seconds per shard.

- [ ] **Step 3: Apply the stop condition**

Read "primary task joins to GWA".

- **≥ 95%** — proceed to Task 5.
- **< 95%** — **stop and report to the user before writing Task 6.** A low join rate means the mapping is lossy in a way that may correlate with task type, and normalising it away silently would bias the strata. Do not add fuzzy matching, zero-padding, case folding, or whitespace stripping on your own initiative.

Also read "distinct GWAs reached" and the thinnest strata. If far fewer than ~40 GWAs appear, or many are near-empty, say so in the note — spec §10 flags an underpopulated frame as a live risk to the 8-per-stratum quota.

- [ ] **Step 4: Write the findings note**

`docs/superpowers/notes/2026-08-05-oei-format-findings.md`, recording: shards probed, rows inspected, share with at least one matched task, the join rate, matched-list length distribution, distinct GWAs reached, the thinnest strata, and the O\*NET file version used.

- [ ] **Step 5: Commit**

```bash
git add scripts/probe_oei.py docs/superpowers/notes/2026-08-05-oei-format-findings.md
git commit -m "chore: probe OEI matched_tasks_filtered format and record join rate"
```

---

### Task 5: Stratified draw

The core sampling logic. Pure function over in-memory rows, no I/O, so it is fully testable without the 1.67M-row corpus.

**Files:**
- Create: `src/h1/sampler.py`
- Test: `tests/test_sampler.py`

**Interfaces:**
- Consumes: nothing
- Produces: `h1.sampler.draw(rows: list[dict], per_stratum: int, seed: int) -> list[dict]` — returns selected rows, each with an added integer `draw_order` starting at 0, sorted by `draw_order`. Input rows must carry a `gwa_id` key.

**Behaviour:**
- Within each GWA, shuffle with the seeded RNG and take `min(per_stratum, available)`. Never backfill a short stratum from a larger one.
- `draw_order` is assigned by round-robin across strata by within-stratum rank: all rank-0 rows first (in sorted GWA order), then all rank-1, and so on. This makes any prefix of `draw_order` a roughly GWA-balanced sample, so batches nest.

- [ ] **Step 1: Write the failing test**

`tests/test_sampler.py`:

```python
from h1.sampler import draw

SEED = 20260805


def _rows(counts: dict[str, int]) -> list[dict]:
    return [
        {"sample_id": f"{gwa}-{i}", "gwa_id": gwa}
        for gwa, n in counts.items()
        for i in range(n)
    ]


def test_takes_the_quota_from_each_full_stratum():
    out = draw(_rows({"A": 20, "B": 20}), per_stratum=8, seed=SEED)
    assert len(out) == 16
    per_gwa = {}
    for r in out:
        per_gwa[r["gwa_id"]] = per_gwa.get(r["gwa_id"], 0) + 1
    assert per_gwa == {"A": 8, "B": 8}


def test_short_strata_are_not_backfilled():
    out = draw(_rows({"A": 20, "B": 3}), per_stratum=8, seed=SEED)
    per_gwa = {}
    for r in out:
        per_gwa[r["gwa_id"]] = per_gwa.get(r["gwa_id"], 0) + 1
    assert per_gwa == {"A": 8, "B": 3}
    assert len(out) == 11


def test_draw_order_is_dense_and_sorted():
    out = draw(_rows({"A": 20, "B": 20}), per_stratum=8, seed=SEED)
    assert [r["draw_order"] for r in out] == list(range(16))


def test_prefixes_are_balanced_across_strata():
    out = draw(_rows({"A": 20, "B": 20, "C": 20}), per_stratum=8, seed=SEED)
    first_six = out[:6]
    per_gwa = {}
    for r in first_six:
        per_gwa[r["gwa_id"]] = per_gwa.get(r["gwa_id"], 0) + 1
    assert per_gwa == {"A": 2, "B": 2, "C": 2}


def test_a_smaller_quota_selects_a_subset_of_a_larger_one():
    # Guards the nesting property at the stratum level: raising per_stratum
    # must only ever add rows, never reshuffle which ones were already in.
    rows = _rows({"A": 20, "B": 20, "C": 20})
    small = draw(rows, per_stratum=2, seed=SEED)
    large = draw(rows, per_stratum=6, seed=SEED)

    def by_gwa(out):
        acc = {}
        for r in out:
            acc.setdefault(r["gwa_id"], []).append(r["sample_id"])
        return acc

    small_by, large_by = by_gwa(small), by_gwa(large)
    for gwa, ids in small_by.items():
        assert ids == large_by[gwa][: len(ids)]


def test_is_deterministic_under_a_fixed_seed():
    rows = _rows({"A": 20, "B": 20})
    a = [r["sample_id"] for r in draw(rows, per_stratum=8, seed=SEED)]
    b = [r["sample_id"] for r in draw(rows, per_stratum=8, seed=SEED)]
    assert a == b


def test_a_different_seed_gives_a_different_selection():
    rows = _rows({"A": 20, "B": 20})
    a = [r["sample_id"] for r in draw(rows, per_stratum=8, seed=SEED)]
    b = [r["sample_id"] for r in draw(rows, per_stratum=8, seed=SEED + 1)]
    assert a != b


def test_does_not_mutate_the_input_rows():
    rows = _rows({"A": 5})
    draw(rows, per_stratum=8, seed=SEED)
    assert all("draw_order" not in r for r in rows)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_sampler.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.sampler'`

- [ ] **Step 3: Write the draw function in `src/h1/sampler.py`**

```python
"""Stratified draw over the OEI corpus, with nesting batches."""

import random
from collections import defaultdict


def draw(rows: list[dict], per_stratum: int, seed: int) -> list[dict]:
    """Draw up to per_stratum rows from each GWA stratum.

    Short strata contribute everything they have and are never backfilled
    from larger ones, because backfilling would reintroduce frequency
    weighting. draw_order round-robins across strata by within-stratum rank,
    so any prefix is itself a roughly balanced stratified sample.
    """
    strata: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        strata[row["gwa_id"]].append(row)

    rng = random.Random(seed)
    selected: dict[str, list[dict]] = {}
    for gwa_id in sorted(strata):
        pool = list(strata[gwa_id])
        rng.shuffle(pool)
        selected[gwa_id] = pool[:per_stratum]

    ordered: list[dict] = []
    for rank in range(per_stratum):
        for gwa_id in sorted(selected):
            if rank < len(selected[gwa_id]):
                ordered.append(dict(selected[gwa_id][rank]))

    for i, row in enumerate(ordered):
        row["draw_order"] = i
    return ordered
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_sampler.py -v`
Expected: PASS, 8 tests

- [ ] **Step 5: Commit**

```bash
git add src/h1/sampler.py tests/test_sampler.py
git commit -m "feat: stratified draw with nesting batch prefixes and no backfill"
```

---

### Task 6: Sampler CLI and the frozen sample file

Wires the draw to the real corpus and writes the immutable pre-registration artifact.

**Files:**
- Modify: `src/h1/sampler.py`
- Test: `tests/test_sampler.py`

**Interfaces:**
- Consumes: `h1.sampler.draw`, `h1.onet.load_crosswalk`, `h1.onet.Crosswalk`
- Produces:
  - `h1.sampler.build_rows(records: list[dict], cw: Crosswalk, shard: str) -> tuple[list[dict], dict]` — `records` are plain dicts from one shard's cheap columns; `shard` is the shard filename, stored on each row so pass 2 knows where to look. Returns `(rows, stats)` with stats keys `total`, `no_matched_task`, `unmappable_task`, `mapped`.
  - `h1.sampler.project_conversation(raw: list[dict]) -> list[dict]` — keeps only `role` and `content` per message.
  - `h1.sampler.write_sample(path: Path, rows: list[dict], header: dict) -> None`

**Output format:** JSON Lines. The **first line is the header record** `{"record_type": "header", ...}`; every subsequent line is `{"record_type": "sample", ...}` with the fields from spec §4.5.

**Two-pass design — this is not optional.** The corpus is 18 GB and `conversation.content` is ~97% of it. Loading all shards would exhaust memory.

- **Pass 1** streams the seven cheap columns from all 41 shards (~6 MB in memory per shard), builds the candidate frame with `gwa_id` and a `shard` tag, and runs `draw()`. No conversation text is read.
- **Pass 2** groups the ~320 selected rows by `shard`, re-opens only those shards, and pulls `conversation` for just the selected `conversation_hash` values, projecting each message to `{role, content}`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_sampler.py`:

```python
import json

import pytest

from h1.onet import Crosswalk
from h1.sampler import build_rows, project_conversation, write_sample


def _crosswalk() -> Crosswalk:
    return Crosswalk(
        task_to_gwa={"101": "4.A.3.b.1", "102": "4.A.2.b.2"},
        gwa_names={"4.A.3.b.1": "Interacting With Computers", "4.A.2.b.2": "Thinking Creatively"},
        task_statements={"101": "Debug software.", "102": "Write copy."},
    )


def _task(task_id, text="t"):
    return {"task_id": task_id, "task_text": text}


def _records() -> list[dict]:
    # Shape matches the real corpus: matched_tasks_filtered is a list of
    # {task_id, task_text} structs, not bare ids.
    return [
        {
            "conversation_hash": "h1", "turn": 1, "model": "m",
            "timestamp": "2024-01-01", "toxic": False, "redacted": False,
            "matched_tasks_filtered": [_task("101")],
        },
        {
            "conversation_hash": "h2", "turn": 2, "model": "m",
            "timestamp": "2024-01-01", "toxic": False, "redacted": False,
            "matched_tasks_filtered": [_task("102"), _task("101")],
        },
        {
            "conversation_hash": "h3", "turn": 3, "model": "m",
            "timestamp": "2024-01-01", "toxic": False, "redacted": False,
            "matched_tasks_filtered": [_task("999")],
        },
        {
            "conversation_hash": "h4", "turn": 4, "model": "m",
            "timestamp": "2024-01-01", "toxic": False, "redacted": False,
            "matched_tasks_filtered": [],
        },
    ]


def test_build_rows_maps_primary_task_to_stratum():
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    by_hash = {r["conversation_hash"]: r for r in rows}
    assert by_hash["h1"]["gwa_id"] == "4.A.3.b.1"
    assert by_hash["h1"]["gwa_name"] == "Interacting With Computers"


def test_build_rows_uses_the_first_matched_task_and_counts_the_rest():
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    by_hash = {r["conversation_hash"]: r for r in rows}
    assert by_hash["h2"]["primary_task_id"] == "102"
    assert by_hash["h2"]["gwa_id"] == "4.A.2.b.2"
    assert by_hash["h2"]["n_matched_tasks"] == 2


def test_build_rows_reports_rather_than_hides_unmappable_conversations():
    rows, stats = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    assert {r["conversation_hash"] for r in rows} == {"h1", "h2"}
    assert stats == {"total": 4, "no_matched_task": 1, "unmappable_task": 1, "mapped": 2}


def test_build_rows_tags_the_shard_so_pass_two_can_find_the_row():
    rows, _ = build_rows(_records(), _crosswalk(), shard="s7.parquet")
    assert all(r["shard"] == "s7.parquet" for r in rows)


def test_build_rows_carries_turn_count_and_covariates():
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    by_hash = {r["conversation_hash"]: r for r in rows}
    assert by_hash["h1"]["n_turns"] == 1
    assert by_hash["h1"]["model"] == "m"
    assert by_hash["h1"]["toxic"] is False


def test_build_rows_does_not_read_conversation_text():
    # Pass 1 records carry no conversation key at all; build_rows must cope.
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    assert all("conversation" not in r for r in rows)


def test_project_conversation_keeps_only_role_and_content():
    raw = [
        {
            "role": "user", "content": "hi", "hashed_ip": "abc",
            "header": {"user-agent": "Mozilla"}, "openai_id": "x",
            "usage": {"total_tokens": 5}, "toxic": False,
        },
        {"role": "assistant", "content": "hello", "hashed_ip": "def"},
    ]
    assert project_conversation(raw) == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]


def test_write_sample_emits_a_header_line_then_samples(tmp_path):
    rows, _ = build_rows(_records(), _crosswalk(), shard="s0.parquet")
    for i, r in enumerate(rows):
        r["draw_order"] = i
        r["sample_id"] = f"s{i}"
        r["conversation"] = [{"role": "user", "content": "hi"}]
    out = tmp_path / "sample.jsonl"
    write_sample(out, rows, header={"seed": 20260805})

    lines = [json.loads(line) for line in out.read_text().splitlines()]
    assert lines[0]["record_type"] == "header"
    assert lines[0]["seed"] == 20260805
    assert all(line["record_type"] == "sample" for line in lines[1:])
    assert len(lines) == len(rows) + 1


def test_write_sample_refuses_to_overwrite(tmp_path):
    out = tmp_path / "sample.jsonl"
    out.write_text("existing\n")
    with pytest.raises(FileExistsError):
        write_sample(out, [], header={})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_sampler.py -v`
Expected: FAIL with `ImportError: cannot import name 'build_rows'`

- [ ] **Step 3: Add `build_rows`, `write_sample` and a CLI to `src/h1/sampler.py`**

```python
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

import h1
from h1.onet import Crosswalk, load_crosswalk

SEED = 20260805
PER_STRATUM = 8

# Everything the sampling frame needs. Deliberately excludes `conversation`,
# which is ~97% of the corpus on disk and is fetched in pass 2 for the ~320
# selected rows only.
FRAME_COLUMNS = [
    "conversation_hash",
    "turn",
    "model",
    "timestamp",
    "toxic",
    "redacted",
    "matched_tasks_filtered",
]


def project_conversation(raw: list[dict]) -> list[dict]:
    """Keep only role and content from each message.

    The corpus stores hashed_ip, user-agent, per-message token usage and
    moderation scores alongside the text. The classifier prompt receives the
    conversation only, so nothing else belongs in the rating store.
    """
    return [
        {"role": m.get("role"), "content": m.get("content")} for m in (raw or [])
    ]


def build_rows(records: list[dict], cw: Crosswalk, shard: str) -> tuple[list[dict], dict]:
    """Turn one shard's frame rows into stratum-tagged candidates.

    matched_tasks_filtered is a list of {task_id, task_text} structs. The
    first entry is the primary task; the count of all matches is kept as a
    covariate. Conversations whose primary task has no GWA are dropped, but
    counted in stats rather than hidden. Each row is tagged with its shard so
    pass 2 knows which file to reopen.
    """
    rows: list[dict] = []
    stats = Counter({"total": 0, "no_matched_task": 0, "unmappable_task": 0})
    for record in records:
        stats["total"] += 1
        matched = list(record["matched_tasks_filtered"] or [])
        if not matched:
            stats["no_matched_task"] += 1
            continue
        primary = str(matched[0]["task_id"])
        gwa_id = cw.task_to_gwa.get(primary)
        if gwa_id is None:
            stats["unmappable_task"] += 1
            continue
        rows.append(
            {
                "conversation_hash": record["conversation_hash"],
                "shard": shard,
                "n_turns": int(record["turn"]),
                "primary_task_id": primary,
                "primary_task_statement": cw.task_statements.get(
                    primary, matched[0].get("task_text", "")
                ),
                "gwa_id": gwa_id,
                "gwa_name": cw.gwa_names.get(gwa_id, gwa_id),
                "n_matched_tasks": len(matched),
                "model": record["model"],
                "timestamp": str(record["timestamp"]),
                "toxic": bool(record["toxic"]),
                "redacted": bool(record["redacted"]),
            }
        )
    stats["mapped"] = len(rows)
    return rows, dict(stats)


def write_sample(path: Path, rows: list[dict], header: dict) -> None:
    """Write the frozen sample file. Refuses to clobber an existing draw."""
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


def _pass_one(shards: list[Path], cw: Crosswalk) -> tuple[list[dict], dict]:
    """Stream cheap columns from every shard to build the candidate frame."""
    rows: list[dict] = []
    totals: Counter = Counter()
    for i, shard in enumerate(shards, 1):
        pf = pq.ParquetFile(shard)
        for batch in pf.iter_batches(batch_size=8192, columns=FRAME_COLUMNS):
            got, stats = build_rows(batch.to_pylist(), cw, shard.name)
            rows.extend(got)
            totals.update(stats)
        print(f"  pass 1: {i}/{len(shards)} shards, {len(rows)} candidates", flush=True)
    return rows, dict(totals)


def _pass_two(oei_dir: Path, selected: list[dict]) -> None:
    """Fetch conversation text for the selected rows only, in place."""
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
        raise RuntimeError(f"no conversation text found for {len(missing)} rows: {missing[:5]}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Draw the H1 stratified sample.")
    ap.add_argument("--oei-dir", type=Path, required=True)
    ap.add_argument("--onet-dir", type=Path, default=Path("data/onet"))
    ap.add_argument("--out", type=Path, default=Path("out/sample.jsonl"))
    ap.add_argument("--per-stratum", type=int, default=PER_STRATUM)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()

    cw = load_crosswalk(args.onet_dir)
    shards = sorted(args.oei_dir.rglob("*.parquet"))
    if not shards:
        raise SystemExit(f"no parquet under {args.oei_dir}")

    print(f"pass 1: building frame from {len(shards)} shards")
    rows, stats = _pass_one(shards, cw)

    selected = draw(rows, per_stratum=args.per_stratum, seed=args.seed)
    print(f"selected {len(selected)} rows; pass 2: fetching conversation text")
    _pass_two(args.oei_dir, selected)

    for row in selected:
        row["sample_id"] = hashlib.sha256(
            f"{row['conversation_hash']}:{args.seed}".encode()
        ).hexdigest()[:16]

    allocation = Counter(r["gwa_id"] for r in selected)
    header = {
        "seed": args.seed,
        "per_stratum": args.per_stratum,
        "sampler_version": h1.__version__,
        "oei_dir": str(args.oei_dir),
        "drawn_at": datetime.now(UTC).isoformat(),
        "frame_stats": stats,
        "realized_allocation": dict(sorted(allocation.items())),
        "n_selected": len(selected),
        "n_strata": len(allocation),
    }
    write_sample(args.out, selected, header)
    print(json.dumps(header, indent=2))


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_sampler.py -v`
Expected: PASS, 17 tests

- [ ] **Step 5: Draw the real sample**

```bash
uv run python -m h1.sampler \
  --oei-dir /Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad \
  --out out/sample.jsonl
shasum -a 256 out/sample.jsonl
```

Pass 1 reads all 41 shards at roughly 8 seconds each, so expect around 6 minutes before pass 2 starts. Memory should stay in the low hundreds of MB — if it climbs into the gigabytes, the two-pass design has been broken and something is reading `conversation` in pass 1.

Record the printed header and the SHA-256 in `docs/superpowers/notes/2026-08-05-oei-format-findings.md`. **Inspect `realized_allocation` and `n_strata`** — if many GWAs came in far under 8, note it; spec §10 flags this as a live risk.

- [ ] **Step 6: Commit**

```bash
git add src/h1/sampler.py tests/test_sampler.py docs/superpowers/notes/2026-08-05-oei-format-findings.md
git commit -m "feat: sampler CLI writing the frozen pre-registration draw"
```

---

### Task 7: SQLite schema and sample loading

**Files:**
- Create: `src/h1/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Consumes: `h1.__version__`
- Produces: `h1.db.connect(path) -> sqlite3.Connection` (creates schema if absent, row factory set to `sqlite3.Row`); `h1.db.load_sample(conn, sample_path: Path, batch_size: int) -> dict` returning the header, storing `batch_size`, `sample_sha256`, `harness_version`, `loaded_at` in `run_config`

- [ ] **Step 1: Write the failing test**

`tests/test_db.py`:

```python
import json

import pytest

from h1 import __version__
from h1.db import connect, load_sample


def _sample_file(tmp_path, n=5):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "sample.jsonl"
    lines = [json.dumps({"record_type": "header", "seed": 20260805})]
    for i in range(n):
        lines.append(
            json.dumps(
                {
                    "record_type": "sample",
                    "sample_id": f"s{i}",
                    "conversation_hash": f"h{i}",
                    "conversation": [{"role": "user", "content": f"msg {i}"}],
                    "n_turns": 1,
                    "primary_task_id": "101",
                    "primary_task_statement": "Debug software.",
                    "gwa_id": "4.A.3.b.1",
                    "gwa_name": "Interacting With Computers",
                    "n_matched_tasks": 1,
                    "draw_order": i,
                    "model": "m",
                    "timestamp": "2024-01-01",
                    "toxic": False,
                    "redacted": False,
                }
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_connect_creates_all_tables(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    names = {
        r["name"]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"samples", "run_config", "assignments", "judgments", "classifier_labels"} <= names


def test_load_sample_inserts_only_the_live_batch(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=5), batch_size=3)
    assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 3
    orders = [r[0] for r in conn.execute("SELECT draw_order FROM samples ORDER BY draw_order")]
    assert orders == [0, 1, 2]


def test_load_sample_records_provenance_in_run_config(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path), batch_size=3)
    cfg = dict(conn.execute("SELECT key, value FROM run_config"))
    assert cfg["batch_size"] == "3"
    assert cfg["harness_version"] == __version__
    assert len(cfg["sample_sha256"]) == 64


def test_load_sample_returns_the_header(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    header = load_sample(conn, _sample_file(tmp_path), batch_size=3)
    assert header["seed"] == 20260805


def test_load_sample_is_idempotent(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    path = _sample_file(tmp_path)
    load_sample(conn, path, batch_size=3)
    load_sample(conn, path, batch_size=3)
    assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 3


def test_load_sample_refuses_a_different_sample_file(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=5), batch_size=3)
    other = _sample_file(tmp_path / "other", n=4)
    with pytest.raises(ValueError, match="different sample file"):
        load_sample(conn, other, batch_size=3)


def test_conversation_round_trips(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path), batch_size=1)
    row = conn.execute("SELECT conversation_json FROM samples").fetchone()
    assert json.loads(row["conversation_json"]) == [{"role": "user", "content": "msg 0"}]
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_db.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.db'`

- [ ] **Step 3: Write `src/h1/db.py`**

```python
"""SQLite store for the rating harness."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import h1

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    sample_id              TEXT PRIMARY KEY,
    conversation_hash      TEXT NOT NULL,
    conversation_json      TEXT NOT NULL,
    n_turns                INTEGER NOT NULL,
    primary_task_id        TEXT,
    primary_task_statement TEXT,
    gwa_id                 TEXT NOT NULL,
    gwa_name               TEXT NOT NULL,
    n_matched_tasks        INTEGER NOT NULL,
    draw_order             INTEGER NOT NULL UNIQUE,
    model                  TEXT,
    timestamp              TEXT,
    toxic                  INTEGER,
    redacted               INTEGER
);

CREATE TABLE IF NOT EXISTS run_config (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assignments (
    rater_id      TEXT NOT NULL,
    sample_id     TEXT NOT NULL,
    phase         TEXT NOT NULL,
    display_order INTEGER NOT NULL,
    PRIMARY KEY (rater_id, sample_id, phase)
);

CREATE TABLE IF NOT EXISTS judgments (
    judgment_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    rater_id         TEXT NOT NULL,
    sample_id        TEXT NOT NULL,
    phase            TEXT NOT NULL,
    label            TEXT,
    confidence       TEXT,
    adequacy         INTEGER,
    note             TEXT,
    unratable_reason TEXT,
    started_at       TEXT NOT NULL,
    submitted_at     TEXT NOT NULL,
    harness_version  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS classifier_labels (
    sample_id      TEXT PRIMARY KEY,
    label          TEXT NOT NULL,
    model_id       TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    run_id         TEXT NOT NULL
);
"""

_SAMPLE_COLUMNS = (
    "sample_id",
    "conversation_hash",
    "conversation_json",
    "n_turns",
    "primary_task_id",
    "primary_task_statement",
    "gwa_id",
    "gwa_name",
    "n_matched_tasks",
    "draw_order",
    "model",
    "timestamp",
    "toxic",
    "redacted",
)


def connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def load_sample(conn: sqlite3.Connection, sample_path: Path, batch_size: int) -> dict:
    """Load the first batch_size samples by draw_order into the store.

    Idempotent for the same file. Refuses a different file, so a store can
    never mix draws.
    """
    sample_path = Path(sample_path)
    digest = hashlib.sha256(sample_path.read_bytes()).hexdigest()
    existing = dict(conn.execute("SELECT key, value FROM run_config"))
    if existing.get("sample_sha256") not in (None, digest):
        raise ValueError(
            "this store was loaded from a different sample file; use a new database"
        )

    records = [json.loads(line) for line in sample_path.read_text().splitlines() if line]
    header = next(r for r in records if r["record_type"] == "header")
    samples = sorted(
        (r for r in records if r["record_type"] == "sample"),
        key=lambda r: r["draw_order"],
    )[:batch_size]

    conn.executemany(
        f"INSERT OR REPLACE INTO samples ({','.join(_SAMPLE_COLUMNS)}) "
        f"VALUES ({','.join('?' * len(_SAMPLE_COLUMNS))})",
        [
            (
                s["sample_id"],
                s["conversation_hash"],
                json.dumps(s["conversation"]),
                s["n_turns"],
                s["primary_task_id"],
                s["primary_task_statement"],
                s["gwa_id"],
                s["gwa_name"],
                s["n_matched_tasks"],
                s["draw_order"],
                s["model"],
                s["timestamp"],
                int(bool(s["toxic"])),
                int(bool(s["redacted"])),
            )
            for s in samples
        ],
    )
    conn.executemany(
        "INSERT OR REPLACE INTO run_config (key, value) VALUES (?, ?)",
        [
            ("batch_size", str(batch_size)),
            ("sample_sha256", digest),
            ("harness_version", h1.__version__),
            ("loaded_at", datetime.now(UTC).isoformat()),
        ],
    )
    conn.commit()
    return header
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_db.py -v`
Expected: PASS, 7 tests

- [ ] **Step 5: Commit**

```bash
git add src/h1/db.py tests/test_db.py
git commit -m "feat: sqlite schema and batch-limited sample loading"
```

---

### Task 8: Per-rater assignment order

Each rater gets an independently shuffled permutation, persisted so it survives restarts.

**Files:**
- Modify: `src/h1/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Consumes: `h1.db.connect`, `h1.db.load_sample`
- Produces: `h1.db.ensure_assignments(conn, rater_id: str, phase: str) -> None`; `h1.db.next_sample(conn, rater_id: str, phase: str) -> sqlite3.Row | None`; `h1.db.progress(conn, rater_id: str, phase: str) -> tuple[int, int]` returning `(judged, total)`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_db.py`:

```python
from h1.db import ensure_assignments, next_sample, progress


def _loaded(tmp_path, n=5, batch=5):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=n), batch_size=batch)
    return conn


def test_assignments_cover_the_live_batch(tmp_path):
    conn = _loaded(tmp_path)
    ensure_assignments(conn, "alice", "blind")
    n = conn.execute(
        "SELECT count(*) FROM assignments WHERE rater_id='alice' AND phase='blind'"
    ).fetchone()[0]
    assert n == 5


def test_each_rater_gets_a_different_order(tmp_path):
    conn = _loaded(tmp_path, n=30, batch=30)
    ensure_assignments(conn, "alice", "blind")
    ensure_assignments(conn, "bob", "blind")
    alice = [
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE rater_id='alice' ORDER BY display_order"
        )
    ]
    bob = [
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE rater_id='bob' ORDER BY display_order"
        )
    ]
    assert sorted(alice) == sorted(bob)
    assert alice != bob


def test_assignments_are_stable_across_calls(tmp_path):
    conn = _loaded(tmp_path, n=30, batch=30)
    ensure_assignments(conn, "alice", "blind")
    first = [
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE rater_id='alice' ORDER BY display_order"
        )
    ]
    ensure_assignments(conn, "alice", "blind")
    second = [
        r[0]
        for r in conn.execute(
            "SELECT sample_id FROM assignments WHERE rater_id='alice' ORDER BY display_order"
        )
    ]
    assert first == second


def test_next_sample_follows_display_order(tmp_path):
    conn = _loaded(tmp_path)
    ensure_assignments(conn, "alice", "blind")
    expected = conn.execute(
        "SELECT sample_id FROM assignments WHERE rater_id='alice' ORDER BY display_order"
    ).fetchone()[0]
    assert next_sample(conn, "alice", "blind")["sample_id"] == expected


def test_next_sample_returns_none_when_finished(tmp_path):
    conn = _loaded(tmp_path, n=1, batch=1)
    ensure_assignments(conn, "alice", "blind")
    sid = next_sample(conn, "alice", "blind")["sample_id"]
    conn.execute(
        "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
        " started_at, submitted_at, harness_version)"
        " VALUES ('alice', ?, 'blind', 'Learning', 'high', 't', 't', 'v')",
        (sid,),
    )
    conn.commit()
    assert next_sample(conn, "alice", "blind") is None


def test_progress_counts_distinct_judged_samples(tmp_path):
    conn = _loaded(tmp_path, n=3, batch=3)
    ensure_assignments(conn, "alice", "blind")
    sid = next_sample(conn, "alice", "blind")["sample_id"]
    for _ in range(2):  # a revision must not double-count
        conn.execute(
            "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
            " started_at, submitted_at, harness_version)"
            " VALUES ('alice', ?, 'blind', 'Learning', 'high', 't', 't', 'v')",
            (sid,),
        )
    conn.commit()
    assert progress(conn, "alice", "blind") == (1, 3)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_db.py -v`
Expected: FAIL with `ImportError: cannot import name 'ensure_assignments'`

- [ ] **Step 3: Add the assignment functions to `src/h1/db.py`**

```python
import random


def ensure_assignments(conn: sqlite3.Connection, rater_id: str, phase: str) -> None:
    """Create this rater's shuffled order for the phase, once.

    The permutation is seeded per rater and phase so it is reproducible, and
    persisted so it survives restarts.
    """
    existing = conn.execute(
        "SELECT count(*) FROM assignments WHERE rater_id = ? AND phase = ?",
        (rater_id, phase),
    ).fetchone()[0]
    if existing:
        return

    sample_ids = [
        r[0] for r in conn.execute("SELECT sample_id FROM samples ORDER BY draw_order")
    ]
    rng = random.Random(f"{rater_id}:{phase}")
    rng.shuffle(sample_ids)
    conn.executemany(
        "INSERT INTO assignments (rater_id, sample_id, phase, display_order)"
        " VALUES (?, ?, ?, ?)",
        [(rater_id, sid, phase, i) for i, sid in enumerate(sample_ids)],
    )
    conn.commit()


def next_sample(conn: sqlite3.Connection, rater_id: str, phase: str):
    """The first sample this rater has not yet judged in this phase."""
    return conn.execute(
        """
        SELECT s.* FROM assignments a
        JOIN samples s ON s.sample_id = a.sample_id
        WHERE a.rater_id = ? AND a.phase = ?
          AND NOT EXISTS (
              SELECT 1 FROM judgments j
              WHERE j.rater_id = a.rater_id
                AND j.sample_id = a.sample_id
                AND j.phase = a.phase
          )
        ORDER BY a.display_order
        LIMIT 1
        """,
        (rater_id, phase),
    ).fetchone()


def progress(conn: sqlite3.Connection, rater_id: str, phase: str) -> tuple[int, int]:
    judged = conn.execute(
        "SELECT count(DISTINCT sample_id) FROM judgments WHERE rater_id = ? AND phase = ?",
        (rater_id, phase),
    ).fetchone()[0]
    total = conn.execute(
        "SELECT count(*) FROM assignments WHERE rater_id = ? AND phase = ?",
        (rater_id, phase),
    ).fetchone()[0]
    return judged, total
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_db.py -v`
Expected: PASS, 13 tests

- [ ] **Step 5: Commit**

```bash
git add src/h1/db.py tests/test_db.py
git commit -m "feat: per-rater shuffled assignment order with resume support"
```

---

### Task 9: Blind rating endpoint

The phase-1 screen and submission path. The blinding and rater-isolation tests here are the ones the whole result rests on.

**Files:**
- Create: `src/h1/app.py`, `src/h1/templates/rate.html`, `src/h1/templates/done.html`, `src/h1/static/style.css`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: everything from `h1.db`, `h1.labels`
- Produces: `h1.app.create_app(db_path) -> fastapi.FastAPI` with routes `GET /rate/{rater_id}`, `POST /rate/{rater_id}/{sample_id}`; and `h1.app.app` built from the `H1_DB` environment variable for `uvicorn`

- [ ] **Step 1: Write the failing test**

`tests/test_app.py`:

```python
import json

import pytest
from fastapi.testclient import TestClient

from h1.app import create_app
from h1.db import connect, load_sample


def _sample_file(tmp_path, n=3):
    path = tmp_path / "sample.jsonl"
    lines = [json.dumps({"record_type": "header", "seed": 1})]
    for i in range(n):
        lines.append(
            json.dumps(
                {
                    "record_type": "sample",
                    "sample_id": f"s{i}",
                    "conversation_hash": f"h{i}",
                    "conversation": [
                        {"role": "user", "content": f"please write **bold** code {i}"},
                        {"role": "assistant", "content": "```python\nx = 1\n```"},
                    ],
                    "n_turns": 2,
                    "primary_task_id": "101",
                    "primary_task_statement": "Debug software.",
                    "gwa_id": "4.A.3.b.1",
                    "gwa_name": "Interacting With Computers",
                    "n_matched_tasks": 1,
                    "draw_order": i,
                    "model": "m",
                    "timestamp": "2024-01-01",
                    "toxic": False,
                    "redacted": False,
                }
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def client(tmp_path):
    db = tmp_path / "r.sqlite"
    conn = connect(db)
    load_sample(conn, _sample_file(tmp_path), batch_size=3)
    conn.execute(
        "INSERT INTO classifier_labels (sample_id, label, model_id, prompt_version, run_id)"
        " VALUES ('s0', 'Feedback Loop', 'claude-opus-5', 'aei-f3', 'run1')"
    )
    conn.execute(
        "INSERT INTO classifier_labels (sample_id, label, model_id, prompt_version, run_id)"
        " VALUES ('s1', 'Feedback Loop', 'claude-opus-5', 'aei-f3', 'run1')"
    )
    conn.execute(
        "INSERT INTO classifier_labels (sample_id, label, model_id, prompt_version, run_id)"
        " VALUES ('s2', 'Feedback Loop', 'claude-opus-5', 'aei-f3', 'run1')"
    )
    conn.commit()
    conn.close()
    return TestClient(create_app(db))


def test_blind_screen_offers_all_six_answers(client):
    body = client.get("/rate/alice").text
    for label in ("Directive", "Feedback Loop", "Task Iteration", "Learning", "Validation", "None"):
        assert f'value="{label}"' in body


def test_blind_screen_never_leaks_the_classifier_label(client):
    # Every sample's classifier label is "Feedback Loop", so a leak would show
    # up as extra occurrences beyond the two the radio option contributes
    # (the value attribute and the visible <strong> text).
    body = client.get("/rate/alice").text
    assert body.count("Feedback Loop") == 2
    assert "claude-opus-5" not in body
    assert "aei-f3" not in body
    assert "run1" not in body
    assert "classifier" not in body.lower()


def test_blind_screen_renders_the_transcript(client):
    body = client.get("/rate/alice").text
    assert "please write" in body
    assert "<strong>bold</strong>" in body
    assert "x = 1" in body


def test_blind_screen_hides_the_onet_task(client):
    # The classifier sees only the conversation; showing the task would give
    # the rater information the classifier lacks.
    body = client.get("/rate/alice").text
    assert "Debug software" not in body
    assert "Interacting With Computers" not in body


def test_submitting_advances_to_the_next_sample(client):
    first = client.get("/rate/alice").text
    sid = first.split('name="sample_id" value="')[1].split('"')[0]
    client.post(
        f"/rate/alice/{sid}",
        data={"label": "Learning", "confidence": "high", "note": "", "started_at": "t0"},
        follow_redirects=False,
    )
    second = client.get("/rate/alice").text
    assert f'value="{sid}"' not in second


def test_alices_judgments_do_not_advance_or_leak_to_bob(client):
    from h1.db import connect as _connect
    from h1.db import progress

    first = client.get("/rate/alice").text
    sid = first.split('name="sample_id" value="')[1].split('"')[0]
    client.post(
        f"/rate/alice/{sid}",
        data={"label": "Learning", "confidence": "high", "note": "", "started_at": "t0"},
        follow_redirects=False,
    )

    conn = _connect(client.app.state.db_path)
    assert progress(conn, "alice", "blind") == (1, 3)
    assert progress(conn, "bob", "blind") == (0, 0)  # bob has not started

    bob_body = client.get("/rate/bob").text
    assert progress(_connect(client.app.state.db_path), "bob", "blind") == (0, 3)
    # bob's queue still contains the sample alice already judged
    bob_ids = {
        r[0]
        for r in _connect(client.app.state.db_path).execute(
            "SELECT sample_id FROM assignments WHERE rater_id='bob'"
        )
    }
    assert sid in bob_ids
    assert "0 / 3" in bob_body


def test_rejects_an_invalid_label(client):
    r = client.post(
        "/rate/alice/s0",
        data={"label": "Directive ", "confidence": "high", "note": "", "started_at": "t0"},
    )
    assert r.status_code == 422


def test_rejects_an_invalid_confidence(client):
    r = client.post(
        "/rate/alice/s0",
        data={"label": "Directive", "confidence": "certain", "note": "", "started_at": "t0"},
    )
    assert r.status_code == 422


def test_cannot_rate_records_a_reason_and_no_label(client):
    client.post(
        "/rate/alice/s0",
        data={"unratable_reason": "corrupted transcript", "started_at": "t0"},
        follow_redirects=False,
    )
    conn = connect(client.app.state.db_path)
    row = conn.execute("SELECT * FROM judgments WHERE sample_id='s0'").fetchone()
    assert row["label"] is None
    assert row["unratable_reason"] == "corrupted transcript"


def test_revisions_append_rather_than_overwrite(client):
    for label in ("Learning", "Validation"):
        client.post(
            "/rate/alice/s0",
            data={"label": label, "confidence": "low", "note": "", "started_at": "t0"},
            follow_redirects=False,
        )
    conn = connect(client.app.state.db_path)
    rows = conn.execute(
        "SELECT label FROM judgments WHERE sample_id='s0' ORDER BY judgment_id"
    ).fetchall()
    assert [r["label"] for r in rows] == ["Learning", "Validation"]


def test_done_screen_when_everything_is_judged(client):
    for sid in ("s0", "s1", "s2"):
        client.post(
            f"/rate/alice/{sid}",
            data={"label": "Learning", "confidence": "high", "note": "", "started_at": "t0"},
            follow_redirects=False,
        )
    assert "complete" in client.get("/rate/alice").text.lower()
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_app.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.app'`

- [ ] **Step 3: Write `src/h1/app.py`**

```python
"""Local two-rater annotation harness."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt

import h1
from h1.db import connect, ensure_assignments, next_sample, progress
from h1.labels import CONFIDENCES, LABELS, NONE, PATTERNS

_HERE = Path(__file__).parent
_md = MarkdownIt("commonmark")  # escapes raw HTML by default

NONE_GUIDANCE = (
    "If you are unsure or there is not enough context to determine the most "
    "representative pattern, return 'None' as your answer. Use 'None' "
    "liberally---for only some conversations will this task be possible."
)

PATTERN_DEFINITIONS = {
    "Directive": "Human delegates complete task execution to AI with minimal interaction",
    "Feedback Loop": (
        "Human and AI engage in iterative dialogue to complete task with human "
        "mainly providing feedback from the environment"
    ),
    "Task Iteration": (
        "Human and AI engage in iterative dialogue to complete a task with the "
        "human refining the AI outputs"
    ),
    "Learning": "Human seeks understanding and explanation rather than direct task completion",
    "Validation": "Human uses AI to check or validate their own work",
}


def _render_turns(conversation_json: str) -> list[dict]:
    turns = json.loads(conversation_json)
    return [
        {"role": t.get("role", "?"), "html": _md.render(str(t.get("content", "")))}
        for t in turns
    ]


def create_app(db_path) -> FastAPI:
    app = FastAPI()
    app.state.db_path = Path(db_path)
    app.mount("/static", StaticFiles(directory=_HERE / "static"), name="static")
    templates = Jinja2Templates(directory=str(_HERE / "templates"))

    @app.get("/rate/{rater_id}")
    def show(request: Request, rater_id: str):
        conn = connect(app.state.db_path)
        ensure_assignments(conn, rater_id, "blind")
        row = next_sample(conn, rater_id, "blind")
        judged, total = progress(conn, rater_id, "blind")
        if row is None:
            return templates.TemplateResponse(
                request, "done.html", {"rater_id": rater_id, "total": total}
            )
        # Only these fields cross the wire. The classifier label and the O*NET
        # task are deliberately absent: the classifier sees the conversation
        # and nothing else, so the rater must too.
        return templates.TemplateResponse(
            request,
            "rate.html",
            {
                "rater_id": rater_id,
                "sample_id": row["sample_id"],
                "turns": _render_turns(row["conversation_json"]),
                "n_turns": row["n_turns"],
                "patterns": PATTERNS,
                "pattern_definitions": PATTERN_DEFINITIONS,
                "none_label": NONE,
                "none_guidance": NONE_GUIDANCE,
                "confidences": CONFIDENCES,
                "judged": judged,
                "total": total,
                "started_at": datetime.now(UTC).isoformat(),
            },
        )

    @app.post("/rate/{rater_id}/{sample_id}")
    def submit(
        rater_id: str,
        sample_id: str,
        started_at: str = Form(...),
        label: str | None = Form(None),
        confidence: str | None = Form(None),
        note: str = Form(""),
        unratable_reason: str | None = Form(None),
    ):
        if unratable_reason:
            label, confidence = None, None
        else:
            if label not in LABELS:
                raise HTTPException(422, f"not a permitted label: {label!r}")
            if confidence not in CONFIDENCES:
                raise HTTPException(422, f"not a permitted confidence: {confidence!r}")

        conn = connect(app.state.db_path)
        conn.execute(
            "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
            " note, unratable_reason, started_at, submitted_at, harness_version)"
            " VALUES (?, ?, 'blind', ?, ?, ?, ?, ?, ?, ?)",
            (
                rater_id,
                sample_id,
                label,
                confidence,
                note,
                unratable_reason,
                started_at,
                datetime.now(UTC).isoformat(),
                h1.__version__,
            ),
        )
        conn.commit()
        return RedirectResponse(f"/rate/{rater_id}", status_code=303)

    return app


app = create_app(os.environ.get("H1_DB", "out/ratings.sqlite"))
```

- [ ] **Step 4: Write `src/h1/templates/rate.html`**

```html
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>H1 rating — {{ rater_id }}</title>
  <link rel="stylesheet" href="/static/style.css">
</head>
<body>
<main>
  <section id="transcript">
    <p class="meta">{{ n_turns }} turns</p>
    {% for turn in turns %}
      <article class="turn {{ turn.role }}">
        <h4>{{ turn.role }}</h4>
        {{ turn.html | safe }}
      </article>
    {% endfor %}
  </section>

  <aside id="decision">
    <p class="progress">{{ judged }} / {{ total }}</p>
    <form method="post" action="/rate/{{ rater_id }}/{{ sample_id }}">
      <input type="hidden" name="sample_id" value="{{ sample_id }}">
      <input type="hidden" name="started_at" value="{{ started_at }}">

      <fieldset>
        <legend>Collaboration pattern</legend>
        {% for p in patterns %}
          <label class="option">
            <input type="radio" name="label" value="{{ p }}" required>
            <strong>{{ p }}</strong>
            <span>{{ pattern_definitions[p] }}</span>
          </label>
        {% endfor %}
        <label class="option none">
          <input type="radio" name="label" value="{{ none_label }}">
          <strong>{{ none_label }}</strong>
          <span>{{ none_guidance }}</span>
        </label>
      </fieldset>

      <fieldset>
        <legend>Confidence</legend>
        {% for c in confidences %}
          <label><input type="radio" name="confidence" value="{{ c }}" required> {{ c }}</label>
        {% endfor %}
      </fieldset>

      <label>Note (optional)<textarea name="note" rows="2"></textarea></label>
      <button type="submit">Submit</button>
    </form>

    <details>
      <summary>Cannot rate this one</summary>
      <form method="post" action="/rate/{{ rater_id }}/{{ sample_id }}">
        <input type="hidden" name="started_at" value="{{ started_at }}">
        <input name="unratable_reason" placeholder="reason" required>
        <button type="submit">Skip with reason</button>
      </form>
    </details>
  </aside>
</main>
</body>
</html>
```

- [ ] **Step 5: Write `src/h1/templates/done.html`**

```html
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>H1 rating — complete</title>
  <link rel="stylesheet" href="/static/style.css">
</head>
<body>
  <main class="centred">
    <h1>Phase complete</h1>
    <p>{{ rater_id }} has judged all {{ total }} samples in this batch.</p>
  </main>
</body>
</html>
```

- [ ] **Step 6: Write `src/h1/static/style.css`**

```css
* { box-sizing: border-box; }
body { margin: 0; font: 16px/1.55 system-ui, sans-serif; color: #16181d; }
main { display: grid; grid-template-columns: minmax(0, 1fr) 26rem; min-height: 100vh; }
main.centred { display: block; padding: 4rem; }

#transcript { padding: 1.5rem 2rem; overflow-y: auto; max-height: 100vh; }
#transcript .meta { color: #6b7280; font-size: .85rem; }
.turn { border-left: 3px solid #d1d5db; padding: .25rem 0 .25rem 1rem; margin: 1rem 0; }
.turn.user { border-color: #2563eb; }
.turn.assistant { border-color: #9ca3af; }
.turn h4 { margin: 0 0 .35rem; font-size: .7rem; text-transform: uppercase; letter-spacing: .06em; color: #6b7280; }
.turn pre { background: #f3f4f6; padding: .75rem; overflow-x: auto; border-radius: 4px; }
.turn img { max-width: 100%; }

#decision { position: sticky; top: 0; align-self: start; max-height: 100vh; overflow-y: auto;
            padding: 1.5rem; border-left: 1px solid #e5e7eb; background: #fafafa; }
.progress { font-variant-numeric: tabular-nums; color: #6b7280; margin-top: 0; }
fieldset { border: 1px solid #e5e7eb; border-radius: 6px; margin: 0 0 1rem; padding: .75rem; }
legend { font-size: .8rem; text-transform: uppercase; letter-spacing: .06em; color: #6b7280; }
.option { display: grid; grid-template-columns: auto 1fr; gap: .4rem .6rem; margin-bottom: .7rem; }
.option span { grid-column: 2; font-size: .82rem; color: #4b5563; }
.option.none { border-top: 1px dashed #d1d5db; padding-top: .7rem; }
textarea, input[name="unratable_reason"] { width: 100%; font: inherit; }
button { font: inherit; padding: .5rem 1.1rem; border-radius: 6px; border: 1px solid #2563eb;
         background: #2563eb; color: #fff; cursor: pointer; }
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `uv run pytest tests/test_app.py -v`
Expected: PASS, 11 tests

- [ ] **Step 8: Commit**

```bash
git add src/h1/app.py src/h1/templates src/h1/static tests/test_app.py
git commit -m "feat: blind rating screen with server-enforced blinding"
```

---

### Task 10: Export

**Files:**
- Create: `src/h1/export.py`
- Test: `tests/test_export.py`

**Interfaces:**
- Consumes: `h1.db.connect`
- Produces: `h1.export.latest_judgments(conn) -> list[dict]`; `h1.export.write_ratings_csv(conn, path) -> None`; `h1.export.write_inspect_dataset(conn, path, rater_id: str) -> None`

**Semantics:** `latest_judgments` returns one row per `(rater_id, sample_id, phase)`, taking the highest `judgment_id` — that is the revision rule from spec §5.7.

- [ ] **Step 1: Write the failing test**

`tests/test_export.py`:

```python
import csv
import json

from h1.db import connect, load_sample
from h1.export import latest_judgments, write_inspect_dataset, write_ratings_csv
from tests.test_db import _sample_file


def _conn(tmp_path):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=3), batch_size=3)
    return conn


def _judge(conn, rater, sid, label, conf="high"):
    conn.execute(
        "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
        " note, started_at, submitted_at, harness_version)"
        " VALUES (?, ?, 'blind', ?, ?, '', 't0', 't1', '0.1.0')",
        (rater, sid, label, conf),
    )
    conn.commit()


def test_latest_judgments_takes_the_most_recent_revision(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    _judge(conn, "alice", "s0", "Validation")
    rows = latest_judgments(conn)
    assert len(rows) == 1
    assert rows[0]["label"] == "Validation"


def test_latest_judgments_keeps_raters_separate(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    _judge(conn, "bob", "s0", "Directive")
    rows = latest_judgments(conn)
    assert {(r["rater_id"], r["label"]) for r in rows} == {
        ("alice", "Learning"),
        ("bob", "Directive"),
    }


def test_ratings_csv_carries_sample_covariates(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    out = tmp_path / "ratings.csv"
    write_ratings_csv(conn, out)
    rows = list(csv.DictReader(out.open()))
    assert rows[0]["gwa_id"] == "4.A.3.b.1"
    assert rows[0]["n_turns"] == "1"
    assert rows[0]["bucket"] == "augmentation"


def test_inspect_dataset_has_input_target_metadata(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    out = tmp_path / "inspect.jsonl"
    write_inspect_dataset(conn, out, rater_id="alice")
    records = [json.loads(line) for line in out.read_text().splitlines()]
    assert len(records) == 1
    assert records[0]["target"] == "Learning"
    assert records[0]["input"] == [{"role": "user", "content": "msg 0"}]
    assert records[0]["metadata"]["gwa_id"] == "4.A.3.b.1"


def test_inspect_dataset_skips_unrated_samples(tmp_path):
    conn = _conn(tmp_path)
    conn.execute(
        "INSERT INTO judgments (rater_id, sample_id, phase, unratable_reason,"
        " started_at, submitted_at, harness_version)"
        " VALUES ('alice', 's0', 'blind', 'corrupt', 't0', 't1', '0.1.0')"
    )
    conn.commit()
    out = tmp_path / "inspect.jsonl"
    write_inspect_dataset(conn, out, rater_id="alice")
    assert out.read_text() == ""
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_export.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.export'`

- [ ] **Step 3: Write `src/h1/export.py`**

```python
"""Export judgments to a tidy CSV and an Inspect-compatible dataset."""

import csv
import json
import sqlite3
from pathlib import Path

from h1.labels import bucket

_LATEST = """
SELECT j.*, s.gwa_id, s.gwa_name, s.n_turns, s.n_matched_tasks,
       s.conversation_hash, s.conversation_json, s.draw_order,
       s.toxic, s.redacted
FROM judgments j
JOIN samples s ON s.sample_id = j.sample_id
WHERE j.judgment_id IN (
    SELECT max(judgment_id) FROM judgments
    GROUP BY rater_id, sample_id, phase
)
ORDER BY j.rater_id, s.draw_order
"""

_CSV_FIELDS = [
    "rater_id", "sample_id", "phase", "label", "bucket", "confidence",
    "adequacy", "note", "unratable_reason", "gwa_id", "gwa_name", "n_turns",
    "n_matched_tasks", "toxic", "redacted", "draw_order", "started_at",
    "submitted_at", "harness_version",
]


def latest_judgments(conn: sqlite3.Connection) -> list[dict]:
    """One row per rater, sample and phase — the most recent revision."""
    return [dict(r) for r in conn.execute(_LATEST)]


def write_ratings_csv(conn: sqlite3.Connection, path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in latest_judgments(conn):
            row["bucket"] = bucket(row["label"]) if row["label"] else ""
            writer.writerow(row)


def write_inspect_dataset(conn: sqlite3.Connection, path, rater_id: str) -> None:
    """Emit {input, target, metadata} for one rater's labelled samples."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in latest_judgments(conn):
            if row["rater_id"] != rater_id or not row["label"]:
                continue
            fh.write(
                json.dumps(
                    {
                        "input": json.loads(row["conversation_json"]),
                        "target": row["label"],
                        "metadata": {
                            "sample_id": row["sample_id"],
                            "conversation_hash": row["conversation_hash"],
                            "gwa_id": row["gwa_id"],
                            "gwa_name": row["gwa_name"],
                            "n_turns": row["n_turns"],
                            "n_matched_tasks": row["n_matched_tasks"],
                            "rater_id": row["rater_id"],
                            "confidence": row["confidence"],
                        },
                    }
                )
                + "\n"
            )
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_export.py -v`
Expected: PASS, 5 tests

- [ ] **Step 5: Commit**

```bash
git add src/h1/export.py tests/test_export.py
git commit -m "feat: export tidy ratings CSV and Inspect-shaped dataset"
```

---

### Task 11: Inter-rater agreement analysis

**Files:**
- Create: `src/h1/analysis.py`
- Test: `tests/test_analysis.py`

**Interfaces:**
- Consumes: `h1.export.latest_judgments`, `h1.labels.bucket`
- Produces: `h1.analysis.cohens_kappa(a: list[str], b: list[str]) -> float`; `h1.analysis.agreement_report(conn, rater_a: str, rater_b: str, phase: str = "blind") -> dict`

**Report keys:** `n`, `raw_agreement`, `cohens_kappa`, `binary_agreement`, `within_bucket_disagreements`, `cross_bucket_disagreements`, `none_rate` (per rater), `agreement_by_confidence`.

- [ ] **Step 1: Write the failing test**

`tests/test_analysis.py`:

```python
import pytest

from h1.analysis import agreement_report, cohens_kappa
from h1.db import connect, load_sample
from tests.test_db import _sample_file


def test_kappa_is_one_for_perfect_agreement():
    assert cohens_kappa(["A", "B", "A"], ["A", "B", "A"]) == pytest.approx(1.0)


def test_kappa_is_zero_for_chance_agreement():
    a = ["A", "A", "B", "B"]
    b = ["A", "B", "A", "B"]
    assert cohens_kappa(a, b) == pytest.approx(0.0)


def test_kappa_is_negative_for_systematic_disagreement():
    assert cohens_kappa(["A", "B"], ["B", "A"]) < 0


def test_kappa_rejects_mismatched_lengths():
    with pytest.raises(ValueError):
        cohens_kappa(["A"], ["A", "B"])


def _conn(tmp_path, n=4):
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n=n), batch_size=n)
    return conn


def _judge(conn, rater, sid, label, conf="high"):
    conn.execute(
        "INSERT INTO judgments (rater_id, sample_id, phase, label, confidence,"
        " note, started_at, submitted_at, harness_version)"
        " VALUES (?, ?, 'blind', ?, ?, '', 't0', 't1', '0.1.0')",
        (rater, sid, label, conf),
    )
    conn.commit()


def test_report_separates_within_and_cross_bucket_disagreement(tmp_path):
    conn = _conn(tmp_path)
    # s0 agree; s1 within-bucket (both augmentation); s2 cross-bucket
    _judge(conn, "alice", "s0", "Learning")
    _judge(conn, "bob", "s0", "Learning")
    _judge(conn, "alice", "s1", "Learning")
    _judge(conn, "bob", "s1", "Validation")
    _judge(conn, "alice", "s2", "Learning")
    _judge(conn, "bob", "s2", "Directive")

    r = agreement_report(conn, "alice", "bob")
    assert r["n"] == 3
    assert r["raw_agreement"] == pytest.approx(1 / 3)
    assert r["within_bucket_disagreements"] == 1
    assert r["cross_bucket_disagreements"] == 1
    assert r["binary_agreement"] == pytest.approx(2 / 3)


def test_report_measures_none_rate_per_rater(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "None")
    _judge(conn, "bob", "s0", "Learning")
    _judge(conn, "alice", "s1", "None")
    _judge(conn, "bob", "s1", "None")
    r = agreement_report(conn, "alice", "bob")
    assert r["none_rate"] == {"alice": pytest.approx(1.0), "bob": pytest.approx(0.5)}


def test_report_only_uses_samples_both_raters_judged(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning")
    _judge(conn, "bob", "s0", "Learning")
    _judge(conn, "alice", "s1", "Directive")  # bob never judged s1
    r = agreement_report(conn, "alice", "bob")
    assert r["n"] == 1


def test_report_breaks_agreement_down_by_confidence(tmp_path):
    conn = _conn(tmp_path)
    _judge(conn, "alice", "s0", "Learning", conf="high")
    _judge(conn, "bob", "s0", "Learning", conf="high")
    _judge(conn, "alice", "s1", "Learning", conf="low")
    _judge(conn, "bob", "s1", "Directive", conf="low")
    r = agreement_report(conn, "alice", "bob")
    assert r["agreement_by_confidence"]["high"] == pytest.approx(1.0)
    assert r["agreement_by_confidence"]["low"] == pytest.approx(0.0)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_analysis.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.analysis'`

- [ ] **Step 3: Write `src/h1/analysis.py`**

```python
"""Inter-rater agreement for the blind phase."""

import sqlite3
from collections import Counter, defaultdict

from h1.export import latest_judgments
from h1.labels import NONE, bucket


def cohens_kappa(a: list[str], b: list[str]) -> float:
    """Cohen's kappa for two raters over the same items."""
    if len(a) != len(b):
        raise ValueError("rater sequences must be the same length")
    if not a:
        raise ValueError("no items to compare")
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    count_a, count_b = Counter(a), Counter(b)
    expected = sum(
        (count_a[k] / n) * (count_b[k] / n) for k in set(count_a) | set(count_b)
    )
    if expected == 1.0:
        return 1.0
    return (observed - expected) / (1 - expected)


def agreement_report(
    conn: sqlite3.Connection, rater_a: str, rater_b: str, phase: str = "blind"
) -> dict:
    """Agreement statistics over the samples both raters labelled."""
    by_rater: dict[str, dict[str, dict]] = defaultdict(dict)
    for row in latest_judgments(conn):
        if row["phase"] == phase and row["label"]:
            by_rater[row["rater_id"]][row["sample_id"]] = row

    a_rows, b_rows = by_rater[rater_a], by_rater[rater_b]
    shared = sorted(set(a_rows) & set(b_rows))
    if not shared:
        raise ValueError("the two raters share no labelled samples")

    a = [a_rows[s]["label"] for s in shared]
    b = [b_rows[s]["label"] for s in shared]

    within = cross = 0
    for x, y in zip(a, b):
        if x == y:
            continue
        if bucket(x) == bucket(y):
            within += 1
        else:
            cross += 1

    # Keyed on rater A's confidence: the question is whether a rater's own
    # hedging predicts disagreement, so one rater's scale has to be the axis.
    by_conf_hits: Counter = Counter()
    by_conf_total: Counter = Counter()
    for s, x, y in zip(shared, a, b):
        conf = a_rows[s]["confidence"]
        by_conf_total[conf] += 1
        by_conf_hits[conf] += x == y

    return {
        "n": len(shared),
        "raw_agreement": sum(x == y for x, y in zip(a, b)) / len(shared),
        "cohens_kappa": cohens_kappa(a, b),
        "binary_agreement": sum(bucket(x) == bucket(y) for x, y in zip(a, b))
        / len(shared),
        "within_bucket_disagreements": within,
        "cross_bucket_disagreements": cross,
        "none_rate": {
            rater_a: sum(x == NONE for x in a) / len(shared),
            rater_b: sum(y == NONE for y in b) / len(shared),
        },
        "agreement_by_confidence": {
            c: by_conf_hits[c] / by_conf_total[c] for c in by_conf_total
        },
    }
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_analysis.py -v`
Expected: PASS, 9 tests

- [ ] **Step 5: Commit**

```bash
git add src/h1/analysis.py tests/test_analysis.py
git commit -m "feat: inter-rater agreement with bucket and confidence breakdowns"
```

---

### Task 12: End-to-end smoke test and runbook

Proves the pipeline holds together and documents how to actually run a rating session.

**Files:**
- Create: `tests/test_end_to_end.py`, `docs/superpowers/notes/rating-runbook.md`
- Test: `tests/test_end_to_end.py`

**Interfaces:**
- Consumes: everything
- Produces: nothing new

- [ ] **Step 1: Write the end-to-end test**

`tests/test_end_to_end.py`:

```python
import json

from fastapi.testclient import TestClient

from h1.analysis import agreement_report
from h1.app import create_app
from h1.db import connect, load_sample
from h1.export import write_inspect_dataset, write_ratings_csv
from h1.onet import Crosswalk
from h1.sampler import build_rows, draw, project_conversation, write_sample


def test_sampler_to_harness_to_export(tmp_path):
    cw = Crosswalk(
        task_to_gwa={"101": "4.A.3.b.1", "102": "4.A.2.b.2"},
        gwa_names={"4.A.3.b.1": "Computers", "4.A.2.b.2": "Creativity"},
        task_statements={"101": "Debug software.", "102": "Write copy."},
    )
    task_ids = ["101", "101", "101", "102", "102", "102"]
    records = [
        {
            "conversation_hash": f"h{i}",
            "turn": 2,
            "model": "m",
            "timestamp": "2024-01-01",
            "toxic": False,
            "redacted": False,
            "matched_tasks_filtered": [{"task_id": tid, "task_text": "t"}],
        }
        for i, tid in enumerate(task_ids)
    ]

    rows, stats = build_rows(records, cw, shard="s0.parquet")
    assert stats["mapped"] == 6
    selected = draw(rows, per_stratum=2, seed=20260805)
    # stand in for pass 2, which needs the real parquet
    for row in selected:
        row["sample_id"] = f"s{row['draw_order']}"
        row["conversation"] = project_conversation(
            [{"role": "user", "content": f"q{row['draw_order']}", "hashed_ip": "x"}]
        )
    sample_path = tmp_path / "sample.jsonl"
    write_sample(sample_path, selected, header={"seed": 20260805})

    db = tmp_path / "r.sqlite"
    conn = connect(db)
    load_sample(conn, sample_path, batch_size=4)
    conn.close()

    client = TestClient(create_app(db))
    for rater, label in (("alice", "Learning"), ("bob", "Learning")):
        for _ in range(4):
            body = client.get(f"/rate/{rater}").text
            sid = body.split('name="sample_id" value="')[1].split('"')[0]
            client.post(
                f"/rate/{rater}/{sid}",
                data={"label": label, "confidence": "high", "note": "", "started_at": "t0"},
                follow_redirects=False,
            )
        assert "complete" in client.get(f"/rate/{rater}").text.lower()

    conn = connect(db)
    report = agreement_report(conn, "alice", "bob")
    assert report["n"] == 4
    assert report["raw_agreement"] == 1.0

    write_ratings_csv(conn, tmp_path / "ratings.csv")
    write_inspect_dataset(conn, tmp_path / "inspect.jsonl", rater_id="alice")
    records = [
        json.loads(line)
        for line in (tmp_path / "inspect.jsonl").read_text().splitlines()
    ]
    assert len(records) == 4
    assert all(r["target"] == "Learning" for r in records)
```

- [ ] **Step 2: Run it**

Run: `uv run pytest tests/test_end_to_end.py -v`
Expected: PASS, 1 test

- [ ] **Step 3: Run the whole suite**

Run: `uv run pytest -v`
Expected: PASS, 73 tests, no failures and no errors. Breakdown: `test_labels` 6, `test_onet` 11, `test_sampler` 17, `test_db` 13, `test_app` 11, `test_export` 5, `test_analysis` 9, `test_end_to_end` 1.

- [ ] **Step 4: Write the runbook**

`docs/superpowers/notes/rating-runbook.md`, covering:

```markdown
# Rating session runbook

## One-time setup
    uv sync
    export OEI=/Users/john/.cache/huggingface/hub/datasets--umich-fatml--OpenEconIndex/snapshots/db3fd2079ad7c2706526e19aafda37701c5883ad
    uv run python -m h1.sampler --oei-dir "$OEI" --out out/sample.jsonl   # ~6 min
    shasum -a 256 out/sample.jsonl     # record this in the findings note

## Load a batch
    uv run python -c "
    from h1.db import connect, load_sample
    load_sample(connect('out/ratings.sqlite'), 'out/sample.jsonl', batch_size=100)
    "

Batch size is fixed for the life of a database. To extend to a larger batch
later, load the same sample.jsonl into a NEW database with the larger size —
the draw_order prefix property guarantees the first 100 are the same samples.

## Run a session
    H1_DB=out/ratings.sqlite uv run uvicorn h1.app:app --port 8000

Rater A opens http://localhost:8000/rate/alice, rater B /rate/bob. Use the
same rater id every session; progress resumes automatically.

## After both raters finish
    uv run python -c "
    from h1.analysis import agreement_report
    from h1.db import connect
    import json
    print(json.dumps(agreement_report(connect('out/ratings.sqlite'), 'alice', 'bob'), indent=2))
    "

## Phase 2 (reveal) — not yet built
Requires the classifier run to populate classifier_labels first. See spec §7.
```

- [ ] **Step 5: Commit**

```bash
git add tests/test_end_to_end.py docs/superpowers/notes/rating-runbook.md
git commit -m "test: end-to-end pipeline smoke test and rating runbook"
```

---

## Not in this plan

Deliberately deferred, tracked so they are not mistaken for oversights:

- **The classifier run** (spec §7). Phase 2 depends on it. It is a separate Inspect task writing to `classifier_labels`.
- **Phase 2 reveal endpoint** (spec §5.2). The schema, assignment table and judgment table all carry a `phase` column and support it; only the route and template are missing. Building it before classifier labels exist would produce untestable code.
- **Classifier comparison analysis** (spec §6.3), including the two-denominator reporting. Depends on `classifier_labels` being populated.
