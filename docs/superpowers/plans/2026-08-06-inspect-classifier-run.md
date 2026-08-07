# Inspect Classifier Run Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the verbatim AEI collaboration-pattern classifier over the frozen 296-sample draw with UK AISI Inspect, emitting `classifier_labels.jsonl` for the harness reveal phase.

**Architecture:** Everything except the eval wiring is a pure function with no Inspect dependency — prompt loading, conversation rendering, answer parsing, draw loading, output writing, and failure reporting are each their own module with their own tests. Only `task.py` and `cli.py` import `inspect_ai`. This keeps the instrument testable offline and confines API risk to two files.

**Tech Stack:** Python 3.12+, `inspect-ai`, pytest, `uv`. Existing `h1` package (FastAPI harness, SQLite, pandas/pyarrow).

**Spec:** `docs/superpowers/specs/2026-08-05-inspect-classifier-run-design.md`. Section references written as "§n" are to the *H1 harness* spec (`2026-08-05-h1-human-rating-harness-design.md`); references to the classifier spec are written as "classifier spec §n".

---

## Baseline

`h1-rating-harness` has landed on `main` and this branch is rebased onto it, so the harness
is present. Verified 2026-08-06 on macOS, re-verified 2026-08-06 on Linux:

| Check | Result |
| :-- | :-- |
| `src/h1/labels.py`, `out/sample.jsonl`, `pyproject.toml` | present |
| `sha256sum out/sample.jsonl` | `bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9` — matches the pinned draw |
| Baseline suite | **102 passed**, warning-free (99 before the section 8.3 schema change) |
| `inspect-ai` | **0.3.252**, in `pyproject.toml` and resolved by `uv sync` |
| `classifier_runs` / `classifier_labels` schema | **already migrated** to the multi-judge shape, see below |

On macOS the hash command is `shasum -a 256`; the digest is the same.

**The schema change of classifier spec section 8.3 has already landed** in `src/h1/db.py`:
`classifier_labels` is keyed `(sample_id, run_id)` with a foreign key into a new
`classifier_runs` provenance table, so several judge models can be stored and compared in
one database. It was done ahead of this plan because no `ratings.sqlite` exists yet, which
makes it a redefinition rather than a migration over live judgments. Nothing in Tasks 1-8
depends on it beyond the column names in Task 5.

**Running the tests.**

```bash
uv run pytest -q
```

That is the only invocation this plan uses. It resolves the environment first, so it works
from a clean checkout with no venv.

**Do not invoke `.venv/bin/python` directly.** A virtualenv is not portable across
platforms: the `.venv` committed to this worktree was built on macOS — `pyvenv.cfg` records
`home = /opt/homebrew/opt/python@3.14/bin` — so on Linux every interpreter symlink in
`.venv/bin/` dangles and the command fails with `No such file or directory`. `uv run`
rebuilds it in place. Earlier drafts of this plan used `.venv/bin/python -m pytest`; that
was a macOS-only shortcut and has been removed throughout.

**If `uv` cannot write its cache** (some sandboxes), point it somewhere writable. Set an
absolute path — do not write `"$TMPDIR/uvcache"`, because `TMPDIR` is routinely unset on
Linux and the value then expands to `/uvcache`, which is not writable:

```bash
export UV_CACHE_DIR="${TMPDIR:-/tmp}/uvcache"
```

**`HOME` redirection is a macOS-only workaround and is not needed on Linux.** Inspect opens
a trace log under the `platformdirs` user data directory at the start of every `eval()`, and
a run dies with `PermissionError` before any model call if that path is not writable. On
macOS `platformdirs` hardcodes `~/Library/Application Support`, which some sandboxes deny;
on Linux it follows XDG and resolves to `~/.local/share/inspect_ai`, which is writable in
this sandbox (verified). Only if that directory is denied:

```bash
export HOME="${TMPDIR:-/tmp}/fakehome" && mkdir -p "$HOME"
```

If the baseline does not pass, stop and report rather than building on it.

## Global Constraints

- **Python >= 3.12**, matching `pyproject.toml`'s `requires-python`.
- **Label strings are imported from `h1.labels`, never re-declared.** `PATTERNS`, `NONE`, `LABELS`. Renaming any of them breaks comparability with AEI's published aggregates.
- **`parse_error` is never a member of `h1.labels.LABELS`** and never merged with `"None"`. `labels.bucket()` must raise on it.
- **Newlines inside message content are preserved exactly** by the renderer. No normalization, no collapsing, no stripping.
- **The prompt asset is the single source of the prompt text.** `src/h1/prompts/aei_collaboration_pattern.txt`.
- **The frozen draw SHA-256 is `bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9`**, 296 samples.
- **No network access in the test suite.** Model calls in tests go through Inspect's `mockllm`.
- **Tests are plain pytest functions**, no classes, matching `tests/test_labels.py` and `tests/test_sampler.py`.
- Run tests with `uv run pytest`.

## File Structure

| File | Responsibility |
| :-- | :-- |
| `src/h1/prompts/aei_collaboration_pattern.txt` | The verbatim prompt. Data, not code. |
| `src/h1/classifier/__init__.py` | Package marker. |
| `src/h1/classifier/prompt.py` | Load the asset, derive `prompt_version`, build the chat user message. |
| `src/h1/classifier/render.py` | Turn list → `Human:`/`Assistant:` string. |
| `src/h1/classifier/parse.py` | Completion → canonical label or `parse_error`, plus `<thinking>`. |
| `src/h1/classifier/dataset.py` | `out/sample.jsonl` → header + records, with hash verification. |
| `src/h1/classifier/output.py` | `classifier_labels.jsonl` writer, header builder, overwrite refusal. |
| `src/h1/classifier/report.py` | Parse-failure rate and its breakdown by turn count and GWA. |
| `src/h1/classifier/task.py` | Inspect `@task`, solver, scorer. **Imports `inspect_ai`.** |
| `src/h1/classifier/cli.py` | Entry point: eval → write → report → exit code. **Imports `inspect_ai`.** |
| `tests/classifier/test_*.py` | One test module per source module. |

---

### Task 1: Prompt asset and loader

The prompt is the instrument. It goes first because every other component consumes it, and because the byte-for-byte agreement test against `app.py` is the guard against the fidelity defect the harness has already suffered once (classifier spec §4.2).

**Files:**
- Create: `src/h1/prompts/aei_collaboration_pattern.txt`
- Create: `src/h1/classifier/__init__.py`
- Create: `src/h1/classifier/prompt.py`
- Create: `tests/classifier/__init__.py`
- Create: `tests/classifier/test_prompt.py`
- Modify: `pyproject.toml` (add `inspect-ai` dependency)

**Interfaces:**
- Consumes: `h1.app.NONE_GUIDANCE`, `h1.app.RATING_INSTRUCTIONS`, `h1.app.PATTERN_DEFINITIONS`.
- Produces: `load_prompt(path=PROMPT_PATH) -> str`, `prompt_version(path=PROMPT_PATH) -> str` (12 hex chars), `user_message(conversation: str, path=PROMPT_PATH) -> str`, `PROMPT_PATH: Path`.

- [ ] **Step 1: Confirm the dependency is present**

Already done — `inspect-ai>=0.3.252` is in `pyproject.toml` and installed. Confirm:

```bash
uv run python -c "import inspect_ai; print(inspect_ai.__version__)"
```

Expected: `0.3.252` or later.

- [ ] **Step 2: Create the package directories**

```bash
mkdir -p src/h1/prompts src/h1/classifier tests/classifier
touch src/h1/classifier/__init__.py tests/classifier/__init__.py
```

- [ ] **Step 3: Write the prompt asset**

Create `src/h1/prompts/aei_collaboration_pattern.txt` with exactly this content. The pattern-definition lines and the two paragraphs beginning "Based on your analysis" and "Before providing" are each a **single long line** — do not rewrap them. The two typographical oddities (`most appears most frequently`, `most representative of the user's response`) are in the published prompt and must not be repaired.

```
Human: Consider the following conversation:

<conversation>
{conversation}
</conversation>

Your task is to analyze human-AI interactions in conversation transcripts to identify the primary collaboration pattern. Focus on how the human structures their requests and engages with the AI assistant. Analyze the interaction according to these collaboration patterns:

- Directive - Human delegates complete task execution to AI with minimal interaction
- Feedback Loop - Human and AI engage in iterative dialogue to complete task with human mainly providing feedback from the environment
- Task Iteration - Human and AI engage in iterative dialogue to complete a task with the human refining the AI outputs
- Learning - Human seeks understanding and explanation rather than direct task completion
- Validation - Human uses AI to check or validate their own work

Based on your analysis, identify which of the above is most representative of the user's response. If multiple patterns are present, select the one that is most appears most frequently. If you are unsure or there is not enough context to determine the most representative pattern, return 'None' as your answer. Use 'None' liberally---for only some conversations will this task be possible.

Before providing your final analysis for each response, use the <thinking> tags to break down your reasoning process. Consider the context, the user's words, and how they align with the defined patterns. Provide your output in the following format:

<thinking>
Your 2-3 sentence thinking about your decision. Include specific examples from the conversation and mention any relevant user response patterns observed.
</thinking>
<answer>
Your classification from the list (including only the name of the collaboration pattern) or 'None'
</answer>

Using this information, identify the primary collaboration pattern in the provided conversation. Ensure your classification is the name of a collaboration pattern or 'None'.

Assistant:
```

- [ ] **Step 4: Write the failing tests**

Create `tests/classifier/test_prompt.py`:

```python
import pytest

from h1.app import NONE_GUIDANCE, PATTERN_DEFINITIONS, RATING_INSTRUCTIONS
from h1.classifier.prompt import PROMPT_PATH, load_prompt, prompt_version, user_message


def test_asset_carries_the_rater_facing_text_verbatim():
    """The rating screen and the classifier must read the same words.

    app.py holds its own copies of these sentences. Two independently
    maintained copies of the instrument drift silently, and the resulting
    rater/classifier disagreement is an artifact rather than a finding.
    """
    text = load_prompt()
    assert NONE_GUIDANCE in text
    for sentence in RATING_INSTRUCTIONS:
        assert sentence in text
    for name, definition in PATTERN_DEFINITIONS.items():
        assert f"- {name} - {definition}" in text


def test_asset_preserves_the_published_oddities():
    text = load_prompt()
    assert "most appears most frequently" in text
    assert "most representative of the user's response" in text


def test_asset_drops_the_page_number_artifact():
    assert "\n25\n" not in load_prompt()


def test_prompt_version_is_twelve_hex_characters():
    version = prompt_version()
    assert len(version) == 12
    assert all(c in "0123456789abcdef" for c in version)


def test_prompt_version_tracks_content(tmp_path):
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("Human: {conversation}\n\nAssistant:", encoding="utf-8")
    b.write_text("Human: {conversation} \n\nAssistant:", encoding="utf-8")
    assert prompt_version(a) == prompt_version(a)
    assert prompt_version(a) != prompt_version(b)


def test_user_message_strips_the_completion_markers():
    message = user_message("Human: hi\n\nAssistant: hello")
    assert not message.startswith("Human: Consider")
    assert message.startswith("Consider the following conversation:")
    assert not message.rstrip().endswith("Assistant:")


def test_user_message_substitutes_the_conversation():
    message = user_message("Human: hi\n\nAssistant: hello")
    assert "<conversation>\nHuman: hi\n\nAssistant: hello\n</conversation>" in message
    assert "{conversation}" not in message


def test_user_message_leaves_braces_in_the_transcript_alone():
    """Transcripts contain code. str.format would explode on a bare brace."""
    message = user_message("Human: {'a': 1}\n\nAssistant: ok")
    assert "{'a': 1}" in message


def test_user_message_rejects_an_asset_without_the_placeholder(tmp_path):
    broken = tmp_path / "broken.txt"
    broken.write_text("Human: nothing here\n\nAssistant:", encoding="utf-8")
    with pytest.raises(ValueError, match="conversation"):
        user_message("x", broken)


def test_prompt_path_points_at_the_asset():
    assert PROMPT_PATH.name == "aei_collaboration_pattern.txt"
    assert PROMPT_PATH.is_file()
```

- [ ] **Step 5: Run the tests to verify they fail**

Run: `uv run pytest tests/classifier/test_prompt.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.classifier.prompt'`

- [ ] **Step 6: Write the implementation**

Create `src/h1/classifier/prompt.py`:

```python
"""The AEI collaboration-pattern prompt, loaded from its asset file.

The asset is the single source of this text. `h1.app` holds rater-facing
copies of the same sentences; a test asserts they agree, because two
independently maintained copies of the instrument drift silently and the
rater/classifier disagreement that follows is an artifact, not a finding.

The asset stores the prompt as published, including the completion-format
`Human:`/`Assistant:` markers, so it can be diffed against Appendix F.3
directly. `prompt_version` therefore hashes the text as published; stripping
the markers is this module's job, not the asset's.
"""

import hashlib
from pathlib import Path

PROMPT_PATH = Path(__file__).parent.parent / "prompts" / "aei_collaboration_pattern.txt"

_PLACEHOLDER = "{conversation}"
_OPENING = "Human: "
_CLOSING = "Assistant:"


def load_prompt(path=PROMPT_PATH) -> str:
    """The asset verbatim."""
    return Path(path).read_text(encoding="utf-8")


def prompt_version(path=PROMPT_PATH) -> str:
    """First 12 hex characters of the asset's SHA-256.

    Derived on read so it cannot drift from the text it names. This is the
    `prompt_version` column of the harness `classifier_labels` table.
    """
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def user_message(conversation: str, path=PROMPT_PATH) -> str:
    """The prompt as a chat user message, with the transcript substituted.

    The published prompt is completion-format. Mapping it to a chat role is a
    departure recorded in the classifier spec section 4.1: everything between
    the markers becomes one user message, and the trailing `Assistant:` becomes
    the turn boundary.
    """
    text = load_prompt(path)
    if not text.startswith(_OPENING):
        raise ValueError(f"{path} does not begin with {_OPENING!r}")
    stripped = text.rstrip()
    if not stripped.endswith(_CLOSING):
        raise ValueError(f"{path} does not end with {_CLOSING!r}")
    body = stripped[len(_OPENING) : -len(_CLOSING)].rstrip()
    if _PLACEHOLDER not in body:
        raise ValueError(f"{path} has no {_PLACEHOLDER} placeholder")
    # replace, not format: transcripts contain braces.
    return body.replace(_PLACEHOLDER, conversation)
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `uv run pytest tests/classifier/test_prompt.py -v`
Expected: PASS, 10 tests.

If `test_asset_carries_the_rater_facing_text_verbatim` fails, the asset and `app.py` genuinely disagree. **Do not edit the test.** Diff the two and fix the asset to match the published prompt; if `app.py` is the one that is wrong, fix `app.py` and say so in the commit.

- [ ] **Step 8: Run the full suite**

Run: `uv run pytest -q`
Expected: 112 passed, no warnings.

- [ ] **Step 9: Commit**

```bash
git add src/h1/prompts src/h1/classifier tests/classifier pyproject.toml uv.lock
git commit -m "feat: AEI prompt asset as the single source of the instrument"
```

---

### Task 2: Conversation renderer

**Files:**
- Create: `src/h1/classifier/render.py`
- Create: `tests/classifier/test_render.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `render_conversation(turns: list[dict]) -> str`, `RENDERER_VERSION: str`.

- [ ] **Step 1: Write the failing tests**

Create `tests/classifier/test_render.py`:

```python
import pytest

from h1.classifier.render import RENDERER_VERSION, render_conversation


def test_renders_alternating_turns_in_the_prompts_own_convention():
    turns = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
    ]
    assert render_conversation(turns) == "Human: hello\n\nAssistant: hi"


def test_renders_a_single_turn():
    assert render_conversation([{"role": "user", "content": "hello"}]) == "Human: hello"


def test_consecutive_same_role_turns_are_kept_in_sequence():
    turns = [
        {"role": "user", "content": "one"},
        {"role": "user", "content": "two"},
    ]
    assert render_conversation(turns) == "Human: one\n\nHuman: two"


def test_newlines_inside_content_survive_exactly():
    """The rater sees these breaks rendered; the classifier must see them too.

    Collapsing single newlines turned 36% of the frozen draw into run-ons on
    the rating screen, worst case 405 lines of source as one paragraph. That
    was fixed on the rater side with breaks=True. The classifier side must not
    acquire the mirror-image defect.
    """
    content = "line one\nline two\n\n\tindented\n"
    rendered = render_conversation([{"role": "user", "content": content}])
    assert rendered == f"Human: {content}"
    assert "line one\nline two" in rendered


def test_unicode_and_markup_pass_through_untouched():
    content = "<script>ok</script> — naïve 日本語 \\n literal"
    assert render_conversation([{"role": "user", "content": content}]) == f"Human: {content}"


def test_empty_content_is_allowed():
    turns = [{"role": "user", "content": ""}, {"role": "assistant", "content": "hi"}]
    assert render_conversation(turns) == "Human: \n\nAssistant: hi"


def test_unsupported_role_fails_loudly():
    with pytest.raises(ValueError, match="system"):
        render_conversation([{"role": "system", "content": "x"}])


def test_empty_conversation_fails_loudly():
    with pytest.raises(ValueError, match="empty"):
        render_conversation([])


def test_missing_role_fails_loudly():
    with pytest.raises(ValueError):
        render_conversation([{"content": "x"}])


def test_rendering_is_stable_across_calls():
    turns = [{"role": "user", "content": "a\nb"}]
    assert render_conversation(turns) == render_conversation(turns)


def test_renderer_version_is_recorded():
    assert isinstance(RENDERER_VERSION, str)
    assert RENDERER_VERSION
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/classifier/test_render.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.classifier.render'`

- [ ] **Step 3: Write the implementation**

Create `src/h1/classifier/render.py`:

```python
"""Serialize a conversation into the prompt's own Human:/Assistant: convention.

The paper does not pin down how `{conversation}` is filled, so this is a real
degree of freedom: a different serialization is a different instrument. It is
kept pure and separately tested for that reason, and `RENDERER_VERSION` is
stamped on every run header so a change is traceable.

Message content is passed through byte-for-byte. Nothing here normalizes
whitespace.
"""

# Bump whenever the output of render_conversation changes for any input.
RENDERER_VERSION = "1.0.0"

_ROLE_LABELS = {"user": "Human", "assistant": "Assistant"}

_SEPARATOR = "\n\n"


def render_conversation(turns: list[dict]) -> str:
    """Turn list to the transcript string the prompt receives."""
    if not turns:
        raise ValueError("cannot render an empty conversation")
    blocks = []
    for index, turn in enumerate(turns):
        role = turn.get("role")
        if role not in _ROLE_LABELS:
            raise ValueError(f"turn {index} has unsupported role {role!r}")
        blocks.append(f"{_ROLE_LABELS[role]}: {turn.get('content', '')}")
    return _SEPARATOR.join(blocks)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/classifier/test_render.py -v`
Expected: PASS, 11 tests.

- [ ] **Step 5: Commit**

```bash
git add src/h1/classifier/render.py tests/classifier/test_render.py
git commit -m "feat: conversation renderer preserving newlines exactly"
```

---

### Task 3: Answer parser

**Files:**
- Create: `src/h1/classifier/parse.py`
- Create: `tests/classifier/test_parse.py`

**Interfaces:**
- Consumes: `h1.labels.LABELS`.
- Produces: `parse_label(completion: str) -> str` (a member of `LABELS`, or `PARSE_ERROR`), `parse_thinking(completion: str) -> str | None`, `PARSE_ERROR: str`.

- [ ] **Step 1: Write the failing tests**

Create `tests/classifier/test_parse.py`:

```python
import pytest

from h1.labels import LABELS, bucket
from h1.classifier.parse import PARSE_ERROR, parse_label, parse_thinking


def _completion(answer: str, thinking: str = "because") -> str:
    return f"<thinking>\n{thinking}\n</thinking>\n<answer>\n{answer}\n</answer>"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Directive", "Directive"),
        ("Feedback Loop", "Feedback Loop"),
        ("Task Iteration", "Task Iteration"),
        ("Learning", "Learning"),
        ("Validation", "Validation"),
        ("None", "None"),
    ],
)
def test_each_label_round_trips(raw, expected):
    assert parse_label(_completion(raw)) == expected


@pytest.mark.parametrize(
    "raw",
    ["feedback loop", "FEEDBACK LOOP", "  Feedback   Loop  ", "feedback\nloop"],
)
def test_casing_and_spacing_normalize_to_the_canonical_string(raw):
    """AEI's own strings are the output vocabulary; casing must not leak."""
    assert parse_label(_completion(raw)) == "Feedback Loop"


def test_quoted_none_is_accepted():
    """The prompt itself writes the label as 'None', so models echo the quotes."""
    assert parse_label(_completion("'None'")) == "None"


def test_missing_answer_tags_is_a_parse_error():
    assert parse_label("<thinking>hm</thinking> I think Directive.") == PARSE_ERROR


def test_prose_around_the_tags_is_tolerated():
    completion = "Sure! <answer>Learning</answer> Hope that helps."
    assert parse_label(completion) == "Learning"


def test_out_of_vocabulary_label_is_a_parse_error():
    assert parse_label(_completion("Collaboration")) == PARSE_ERROR


def test_empty_answer_is_a_parse_error():
    assert parse_label(_completion("")) == PARSE_ERROR


def test_repeated_identical_answers_are_accepted():
    completion = "<answer>Learning</answer><answer>Learning</answer>"
    assert parse_label(completion) == "Learning"


def test_conflicting_answers_are_a_parse_error():
    completion = "<answer>Learning</answer><answer>Validation</answer>"
    assert parse_label(completion) == PARSE_ERROR


def test_thinking_is_extracted():
    assert parse_thinking(_completion("Learning", "the user asks why")) == "the user asks why"


def test_thinking_is_none_when_absent():
    assert parse_thinking("<answer>Learning</answer>") is None


def test_malformed_thinking_is_none_and_does_not_break_the_label():
    completion = "<thinking>unclosed <answer>Learning</answer>"
    assert parse_thinking(completion) is None
    assert parse_label(completion) == "Learning"


def test_parse_error_is_not_a_label():
    """None is a substantive judgment; parse_error is an instrument failure.

    Merging them would inflate a published AEI metric with transport failures
    and corrupt the rater confusion matrix.
    """
    assert PARSE_ERROR not in LABELS
    with pytest.raises(ValueError):
        bucket(PARSE_ERROR)


def test_every_successful_parse_is_a_known_label():
    for label in LABELS:
        assert parse_label(_completion(label)) in LABELS
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/classifier/test_parse.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.classifier.parse'`

- [ ] **Step 3: Write the implementation**

Create `src/h1/classifier/parse.py`:

```python
"""Extract the classifier's answer from a model completion.

`PARSE_ERROR` is deliberately not a member of `h1.labels.LABELS`. "None" is a
judgment the prompt actively solicits ("Use 'None' liberally") and a published
AEI metric; a parse failure is the instrument breaking. A sibling project
merged the two into one `unclear` bucket and produced complete-looking runs
whose every record was `unclear`, with no error raised.
"""

import re

from h1.labels import LABELS

PARSE_ERROR = "parse_error"

_ANSWER = re.compile(r"<answer>(.*?)</answer>", re.DOTALL | re.IGNORECASE)
_THINKING = re.compile(r"<thinking>(.*?)</thinking>", re.DOTALL | re.IGNORECASE)

# Canonical casing is what gets recorded: h1.labels warns that renaming these
# strings breaks comparability with AEI's published aggregates.
_CANONICAL = {" ".join(label.lower().split()): label for label in LABELS}


def _normalize(raw: str) -> str:
    return " ".join(raw.strip().strip("'\"").lower().split())


def parse_label(completion: str) -> str:
    """The label in `<answer>`, canonically cased, or PARSE_ERROR."""
    answers = {_normalize(match) for match in _ANSWER.findall(completion)}
    if len(answers) != 1:
        # zero: no tags. more than one: the model contradicted itself.
        return PARSE_ERROR
    return _CANONICAL.get(answers.pop(), PARSE_ERROR)


def parse_thinking(completion: str) -> str | None:
    """The contents of `<thinking>`, or None if absent or malformed."""
    match = _THINKING.search(completion)
    return match.group(1).strip() if match else None
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/classifier/test_parse.py -v`
Expected: PASS, 22 tests (the parametrized cases count individually).

- [ ] **Step 5: Commit**

```bash
git add src/h1/classifier/parse.py tests/classifier/test_parse.py
git commit -m "feat: answer parser keeping parse_error distinct from None"
```

---

### Task 4: Frozen draw loader

**Files:**
- Create: `src/h1/classifier/dataset.py`
- Create: `tests/classifier/test_dataset.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `load_draw(path, expected_sha256=DRAW_SHA256) -> tuple[dict, list[dict]]`, `sample_metadata(record: dict) -> dict`, `file_sha256(path) -> str`, `DRAW_SHA256: str`, `DRAW_PATH: Path`, `METADATA_FIELDS: tuple[str, ...]`.

- [ ] **Step 1: Write the failing tests**

Create `tests/classifier/test_dataset.py`:

```python
import json

import pytest

from h1.classifier.dataset import (
    DRAW_PATH,
    DRAW_SHA256,
    METADATA_FIELDS,
    file_sha256,
    load_draw,
    sample_metadata,
)

_HEADER = {"record_type": "header", "seed": 20260805, "n_selected": 2, "n_strata": 1}

_RECORDS = [
    {
        "record_type": "sample",
        "sample_id": "aaa",
        "conversation_hash": "h1",
        "shard": "train-00000-of-00041.parquet",
        "n_turns": 2,
        "primary_task_id": "3924",
        "primary_task_statement": "Prepare reports",
        "gwa_id": "4.A.1.a.1",
        "gwa_name": "Getting Information",
        "n_matched_tasks": 3,
        "model": "gpt-4o-mini",
        "timestamp": "2024-11-25 06:12:57",
        "toxic": False,
        "redacted": False,
        "draw_order": 0,
        "conversation": [{"role": "user", "content": "hi"}],
    },
    {
        "record_type": "sample",
        "sample_id": "bbb",
        "conversation_hash": "h2",
        "shard": "train-00001-of-00041.parquet",
        "n_turns": 1,
        "primary_task_id": "1",
        "primary_task_statement": "Do a thing",
        "gwa_id": "4.A.1.a.2",
        "gwa_name": "Monitoring",
        "n_matched_tasks": 1,
        "model": "gpt-4o-mini",
        "timestamp": "2024-11-26 06:12:57",
        "toxic": False,
        "redacted": False,
        "draw_order": 1,
        "conversation": [{"role": "user", "content": "yo"}],
    },
]


def _write_draw(tmp_path, records=_RECORDS, header=_HEADER):
    path = tmp_path / "sample.jsonl"
    lines = [json.dumps(header)] + [json.dumps(r) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_header_is_separated_from_the_samples(tmp_path):
    path = _write_draw(tmp_path)
    header, records = load_draw(path, expected_sha256=None)
    assert header["seed"] == 20260805
    assert len(records) == 2
    assert all(r["record_type"] == "sample" for r in records)


def test_hash_mismatch_fails_loudly(tmp_path):
    """A label set attributed to the wrong draw is worse than no label set."""
    path = _write_draw(tmp_path)
    with pytest.raises(ValueError, match="sha256"):
        load_draw(path, expected_sha256="0" * 64)


def test_matching_hash_is_accepted(tmp_path):
    path = _write_draw(tmp_path)
    header, records = load_draw(path, expected_sha256=file_sha256(path))
    assert len(records) == 2


def test_a_draw_without_a_header_fails_loudly(tmp_path):
    path = tmp_path / "sample.jsonl"
    path.write_text(json.dumps(_RECORDS[0]) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="header"):
        load_draw(path, expected_sha256=None)


def test_blank_lines_are_ignored(tmp_path):
    path = _write_draw(tmp_path)
    path.write_text(path.read_text(encoding="utf-8") + "\n\n", encoding="utf-8")
    _, records = load_draw(path, expected_sha256=None)
    assert len(records) == 2


def test_sample_metadata_carries_the_covariates():
    metadata = sample_metadata(_RECORDS[0])
    assert set(metadata) == set(METADATA_FIELDS)
    assert metadata["gwa_id"] == "4.A.1.a.1"
    assert metadata["n_turns"] == 2
    assert "conversation" not in metadata


def test_the_real_frozen_draw_loads_at_its_published_hash():
    """The pre-registration anchor. If this fails, the draw moved."""
    header, records = load_draw(DRAW_PATH)
    assert file_sha256(DRAW_PATH) == DRAW_SHA256
    assert len(records) == 296
    assert header["n_selected"] == 296
    assert header["n_strata"] == 37
    assert len({r["sample_id"] for r in records}) == 296
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/classifier/test_dataset.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.classifier.dataset'`

- [ ] **Step 3: Write the implementation**

Create `src/h1/classifier/dataset.py`:

```python
"""Load the frozen pre-registration draw.

`out/sample.jsonl` is tracked in git because `header.drawn_at` embeds
wall-clock time: a same-seed re-run reproduces the records but not the
published SHA-256. The hash is the anchor that ties a label set to a specific
draw, so verifying it is not optional here.
"""

import hashlib
import json
from pathlib import Path

DRAW_PATH = Path(__file__).parent.parent.parent.parent / "out" / "sample.jsonl"

DRAW_SHA256 = "bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9"

# Carried into the eval log so covariate checks — in particular whether turn
# count alone recovers the label — need only the log.
METADATA_FIELDS = (
    "conversation_hash",
    "gwa_id",
    "gwa_name",
    "n_turns",
    "n_matched_tasks",
    "primary_task_id",
    "draw_order",
    "shard",
    "model",
    "timestamp",
    "toxic",
    "redacted",
)


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_draw(path=DRAW_PATH, expected_sha256=DRAW_SHA256) -> tuple[dict, list[dict]]:
    """Return (header, sample records). Pass expected_sha256=None to skip the check."""
    path = Path(path)
    if expected_sha256 is not None:
        actual = file_sha256(path)
        if actual != expected_sha256:
            raise ValueError(
                f"{path} sha256 {actual} does not match expected {expected_sha256}"
            )
    header = None
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if obj.get("record_type") == "header":
            header = obj
        else:
            records.append(obj)
    if header is None:
        raise ValueError(f"{path} has no header record")
    return header, records


def sample_metadata(record: dict) -> dict:
    """The covariates, without the transcript."""
    return {field: record.get(field) for field in METADATA_FIELDS}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/classifier/test_dataset.py -v`
Expected: PASS, 7 tests.

If `test_the_real_frozen_draw_loads_at_its_published_hash` fails, **stop**. Either `DRAW_PATH` resolves wrongly or the tracked draw has changed; the second is a pre-registration problem, not a code problem.

- [ ] **Step 5: Commit**

```bash
git add src/h1/classifier/dataset.py tests/classifier/test_dataset.py
git commit -m "feat: frozen draw loader with pre-registration hash verification"
```

---

### Task 5: Output writer

**Files:**
- Create: `src/h1/classifier/output.py`
- Create: `tests/classifier/test_output.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `write_labels(path, header: dict, records: list[dict]) -> None`, `run_header(**kwargs) -> dict`, `TABLE_COLUMNS: tuple[str, ...]`, `RECORD_COLUMNS: tuple[str, ...]`.

- [ ] **Step 1: Write the failing tests**

Create `tests/classifier/test_output.py`:

```python
import json

import pytest

from h1.classifier.output import (
    RECORD_COLUMNS,
    TABLE_COLUMNS,
    run_header,
    write_labels,
)


def _record(sample_id="aaa", label="Learning"):
    return {
        "sample_id": sample_id,
        "label": label,
        "model_id": "anthropic/claude-sonnet-5",
        "prompt_version": "abc123def456",
        "run_id": "run-1",
        "thinking": "the user asks why",
        "raw_completion": "<answer>Learning</answer>",
    }


def _header():
    return run_header(
        model_id="anthropic/claude-sonnet-5",
        model_params={"temperature": 0.0},
        prompt_version="abc123def456",
        renderer_version="1.0.0",
        run_id="run-1",
        draw_sha256="bcf3e812",
        inspect_version="0.3.0",
        h1_version="0.1.0",
    )


def test_table_columns_match_the_harness_schema():
    """These three are the classifier_labels columns in src/h1/db.py.

    `run_id` is half the primary key: the table stores several judge models
    over the same samples (classifier spec section 8.3).
    """
    assert TABLE_COLUMNS == ("sample_id", "run_id", "label")


def test_records_also_carry_the_run_level_fields():
    """Redundant with the header, and checked against it by the importer."""
    assert RECORD_COLUMNS == ("sample_id", "run_id", "label", "model_id", "prompt_version")


def test_writes_a_header_then_one_line_per_record(tmp_path):
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record("aaa"), _record("bbb")])
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert lines[0]["record_type"] == "header"
    assert [line["sample_id"] for line in lines[1:]] == ["aaa", "bbb"]
    assert all(line["record_type"] == "label" for line in lines[1:])


def test_records_carry_every_required_column(tmp_path):
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record()])
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[1])
    for column in RECORD_COLUMNS:
        assert column in record


def test_the_header_names_the_run_its_records_belong_to(tmp_path):
    """A file is one run: the header is that run's `classifier_runs` row."""
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record("aaa"), _record("bbb")])
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert {line["run_id"] for line in lines[1:]} == {lines[0]["run_id"]}


def test_thinking_and_raw_completion_are_retained(tmp_path):
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record()])
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[1])
    assert record["thinking"] == "the user asks why"
    assert record["raw_completion"] == "<answer>Learning</answer>"


def test_refuses_to_overwrite_an_existing_label_set(tmp_path):
    """A label set is evidence. Clobbering one loses its provenance."""
    path = tmp_path / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record()])
    with pytest.raises(FileExistsError):
        write_labels(path, _header(), [_record()])


def test_a_record_missing_a_table_column_fails_loudly(tmp_path):
    path = tmp_path / "classifier_labels.jsonl"
    broken = _record()
    del broken["run_id"]
    with pytest.raises(ValueError, match="run_id"):
        write_labels(path, _header(), [broken])


def test_header_carries_the_provenance_fields():
    header = _header()
    for field in (
        "model_id",
        "model_params",
        "prompt_version",
        "renderer_version",
        "run_id",
        "draw_sha256",
        "inspect_version",
        "h1_version",
        "written_at",
    ):
        assert field in header


def test_creates_the_parent_directory(tmp_path):
    path = tmp_path / "nested" / "classifier_labels.jsonl"
    write_labels(path, _header(), [_record()])
    assert path.is_file()
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/classifier/test_output.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.classifier.output'`

- [ ] **Step 3: Write the implementation**

Create `src/h1/classifier/output.py`:

```python
"""Write a run's classifier labels.

`sample_id`, `run_id` and `label` are exactly the columns of the harness's
`classifier_labels` table (src/h1/db.py), so the importer is a straight load.
`model_id` and `prompt_version` are run-level facts, carried redundantly on
each record so a single line is self-describing; the importer checks them
against the header and refuses a file where they disagree. `thinking` and
`raw_completion` are additive and ignored by it.

One file per run, never appended to: the header is the `classifier_runs` row,
and a file spanning two models could not have one. See classifier spec section
6.3 for the naming convention across judge models.

Writing a file rather than the database keeps the run repeatable and
inspectable without touching a database that holds live judgments.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

# The `classifier_labels` columns.
TABLE_COLUMNS = ("sample_id", "run_id", "label")

# What every record must carry: the table columns plus the run-level fields the
# importer cross-checks against the header.
RECORD_COLUMNS = (*TABLE_COLUMNS, "model_id", "prompt_version")


def run_header(
    *,
    model_id: str,
    model_params: dict,
    prompt_version: str,
    renderer_version: str,
    run_id: str,
    draw_sha256: str,
    inspect_version: str,
    h1_version: str,
) -> dict:
    """Provenance for the run. `draw_sha256` is the load-bearing field."""
    return {
        "model_id": model_id,
        "model_params": model_params,
        "prompt_version": prompt_version,
        "renderer_version": renderer_version,
        "run_id": run_id,
        "draw_sha256": draw_sha256,
        "inspect_version": inspect_version,
        "h1_version": h1_version,
        "written_at": datetime.now(UTC).isoformat(),
    }


def write_labels(path, header: dict, records: list[dict]) -> None:
    """Write the header and one line per label. Never overwrites."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(
            f"{path} already exists. A label set is evidence: write to a new path "
            "rather than replacing one."
        )
    for record in records:
        missing = [column for column in RECORD_COLUMNS if column not in record]
        if missing:
            raise ValueError(
                f"record {record.get('sample_id')!r} is missing columns: {missing}"
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps({"record_type": "header", **header}) + "\n")
        for record in records:
            handle.write(json.dumps({"record_type": "label", **record}) + "\n")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/classifier/test_output.py -v`
Expected: PASS, 10 tests.

- [ ] **Step 5: Commit**

```bash
git add src/h1/classifier/output.py tests/classifier/test_output.py
git commit -m "feat: label writer on the classifier_labels schema, no overwrite"
```

---

### Task 6: Parse-failure report

The threshold is not only a sanity guard. Every skipped sample leaves the reveal phase's denominator, and length-correlated failures would preferentially delete `Task Iteration` and `Feedback Loop` — the augmentation side. The breakdown is what distinguishes a nuisance from a bias.

**Files:**
- Create: `src/h1/classifier/report.py`
- Create: `tests/classifier/test_report.py`

**Interfaces:**
- Consumes: `h1.classifier.parse.PARSE_ERROR`.
- Produces: `parse_error_report(records: list[dict], threshold: float = DEFAULT_THRESHOLD) -> dict`, `format_report(report: dict) -> str`, `DEFAULT_THRESHOLD: float`. Input records need `label`, `n_turns` and `gwa_id`.

- [ ] **Step 1: Write the failing tests**

Create `tests/classifier/test_report.py`:

```python
import pytest

from h1.classifier.parse import PARSE_ERROR
from h1.classifier.report import DEFAULT_THRESHOLD, format_report, parse_error_report


def _records(specs):
    return [
        {"label": label, "n_turns": n_turns, "gwa_id": gwa}
        for label, n_turns, gwa in specs
    ]


def test_counts_and_rate():
    records = _records(
        [("Learning", 1, "A"), ("Directive", 2, "A"), (PARSE_ERROR, 3, "B")]
    )
    report = parse_error_report(records)
    assert report["n"] == 3
    assert report["n_parse_error"] == 1
    assert report["rate"] == pytest.approx(1 / 3)


def test_a_clean_run_is_under_threshold():
    report = parse_error_report(_records([("Learning", 1, "A")] * 20))
    assert report["rate"] == 0.0
    assert report["over_threshold"] is False


def test_the_threshold_is_five_percent_by_default():
    assert DEFAULT_THRESHOLD == 0.05


def test_exceeding_the_threshold_is_flagged():
    records = _records([("Learning", 1, "A")] * 9 + [(PARSE_ERROR, 1, "A")])
    assert parse_error_report(records)["over_threshold"] is True


def test_threshold_is_configurable():
    records = _records([("Learning", 1, "A")] * 9 + [(PARSE_ERROR, 1, "A")])
    assert parse_error_report(records, threshold=0.5)["over_threshold"] is False


def test_none_is_never_counted_as_a_failure():
    """None is a judgment the prompt solicits, not an instrument failure."""
    report = parse_error_report(_records([("None", 1, "A")] * 10))
    assert report["n_parse_error"] == 0
    assert report["rate"] == 0.0


def test_breakdown_by_turn_bucket_finds_a_concentrated_failure():
    """A failure concentrated in the long tail deletes the augmentation modes."""
    records = _records(
        [("Learning", 1, "A")] * 10 + [(PARSE_ERROR, 40, "A")] * 3
    )
    buckets = parse_error_report(records)["by_turn_bucket"]
    assert buckets["1"]["n_parse_error"] == 0
    assert buckets["11+"]["n_parse_error"] == 3
    assert buckets["11+"]["rate"] == pytest.approx(1.0)


def test_breakdown_by_gwa():
    records = _records(
        [("Learning", 1, "A")] * 3 + [(PARSE_ERROR, 1, "B")] + [("Learning", 1, "B")]
    )
    by_gwa = parse_error_report(records)["by_gwa"]
    assert by_gwa["A"]["n_parse_error"] == 0
    assert by_gwa["B"]["n_parse_error"] == 1
    assert by_gwa["B"]["n"] == 2


def test_empty_input_does_not_divide_by_zero():
    report = parse_error_report([])
    assert report["n"] == 0
    assert report["rate"] == 0.0
    assert report["over_threshold"] is False


def test_zero_turns_fails_loudly():
    with pytest.raises(ValueError, match="n_turns"):
        parse_error_report(_records([("Learning", 0, "A")]))


def test_format_report_mentions_the_rate_and_the_worst_bucket():
    records = _records([("Learning", 1, "A")] * 10 + [(PARSE_ERROR, 40, "A")] * 3)
    text = format_report(parse_error_report(records))
    assert "parse_error" in text
    assert "11+" in text
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/classifier/test_report.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.classifier.report'`

- [ ] **Step 3: Write the implementation**

Create `src/h1/classifier/report.py`:

```python
"""Parse-failure reporting.

The rate is a power constraint, not just a diagnostic: every parse failure is
a row the importer skips, so it leaves the reveal phase's denominator. At 296
samples the 5% default permits about 15 losses against a 95% interval of
roughly +/-3.4pp.

A rate that passes the threshold but concentrates in one region is worse than
its size suggests. The long multi-turn tail is where Task Iteration and
Feedback Loop concentrate, so length-correlated failures preferentially delete
the augmentation-side labels. Hence the breakdowns.
"""

from h1.classifier.parse import PARSE_ERROR

DEFAULT_THRESHOLD = 0.05

_TURN_BUCKETS = ((1, 1), (2, 3), (4, 10), (11, None))


def _turn_bucket(n_turns) -> str:
    n_turns = int(n_turns)
    if n_turns < 1:
        raise ValueError(f"n_turns must be at least 1, got {n_turns}")
    for low, high in _TURN_BUCKETS:
        if high is None:
            return f"{low}+"
        if low <= n_turns <= high:
            return str(low) if low == high else f"{low}-{high}"
    raise AssertionError("unreachable: the last bucket is open-ended")


def _tally(records, key) -> dict:
    groups: dict[str, dict] = {}
    for record in records:
        cell = groups.setdefault(key(record), {"n": 0, "n_parse_error": 0})
        cell["n"] += 1
        if record["label"] == PARSE_ERROR:
            cell["n_parse_error"] += 1
    for cell in groups.values():
        cell["rate"] = cell["n_parse_error"] / cell["n"]
    return groups


def parse_error_report(records: list[dict], threshold: float = DEFAULT_THRESHOLD) -> dict:
    """Rate overall, by turn-count bucket, and by GWA."""
    total = len(records)
    failures = sum(1 for record in records if record["label"] == PARSE_ERROR)
    rate = failures / total if total else 0.0
    return {
        "n": total,
        "n_parse_error": failures,
        "rate": rate,
        "threshold": threshold,
        "over_threshold": rate > threshold,
        "by_turn_bucket": _tally(records, lambda r: _turn_bucket(r["n_turns"])),
        "by_gwa": _tally(records, lambda r: r["gwa_id"]),
    }


def format_report(report: dict) -> str:
    """Human-readable summary for the CLI."""
    lines = [
        f"parse_error: {report['n_parse_error']}/{report['n']} "
        f"({report['rate']:.1%}, threshold {report['threshold']:.1%})"
    ]
    lines.append("  by turn count:")
    for bucket, cell in sorted(report["by_turn_bucket"].items()):
        lines.append(
            f"    {bucket:>6}  {cell['n_parse_error']:>3}/{cell['n']:<4} {cell['rate']:.1%}"
        )
    worst = sorted(
        report["by_gwa"].items(), key=lambda kv: (-kv[1]["rate"], kv[0])
    )[:5]
    lines.append("  worst GWAs:")
    for gwa, cell in worst:
        lines.append(
            f"    {gwa:>12}  {cell['n_parse_error']:>3}/{cell['n']:<4} {cell['rate']:.1%}"
        )
    return "\n".join(lines)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/classifier/test_report.py -v`
Expected: PASS, 11 tests.

- [ ] **Step 5: Commit**

```bash
git add src/h1/classifier/report.py tests/classifier/test_report.py
git commit -m "feat: parse-failure report with turn-count and GWA breakdowns"
```

---

### Task 7: Inspect task

**The API below is verified against `inspect_ai` 0.3.252**, by running it — imports, `Score` and `Sample` field names, `@scorer(metrics=[])`, a `mockllm` round trip, and the log accessors. Write it as given.

**Files:**
- Create: `src/h1/classifier/task.py`
- Create: `tests/classifier/test_task.py`

**Interfaces:**
- Consumes: `prompt.user_message`, `prompt.prompt_version`, `render.render_conversation`, `parse.parse_label`, `parse.parse_thinking`, `parse.PARSE_ERROR`, `dataset.load_draw`, `dataset.sample_metadata`, `dataset.DRAW_PATH`, `dataset.DRAW_SHA256`.
- Produces: `collaboration_pattern(sample_path=DRAW_PATH, expected_sha256=DRAW_SHA256) -> Task`, `build_samples(records: list[dict]) -> list[Sample]`, `collaboration_pattern_scorer() -> Scorer`.

- [ ] **Step 1: Note the verified API facts**

No action; these were confirmed by running them on 0.3.252, and three of them contradict what a reasonable guess would produce:

| Fact | Value |
| :-- | :-- |
| `Score` fields | `value`, `answer`, `explanation`, `metadata`, `history` |
| `Sample` fields | `input`, `choices`, `target`, `id`, `metadata`, `sandbox`, `files`, `setup`, `checkpoint` |
| `@scorer(metrics=[])` | accepted; an empty metric list is legal |
| `Score(value=...)` | accepts a plain string |
| `log.samples[i].scores` | a **dict keyed by scorer name**, not a list |
| `log.eval.model`, `log.eval.run_id` | present |
| **`eval()` has no `temperature` parameter** | pass it through `**kwargs`; it lands at `log.plan.config.temperature` |
| **`mockllm` `custom_outputs`** | `Iterable[ModelOutput]` or a callable returning one — **not strings** |
| `eval()` default log dir | `./logs`; pass `log_dir` in tests to avoid littering the repo |

A callable is the right shape for `custom_outputs` in a multi-sample test: an iterable is consumed and the second sample would fall back to mockllm's default output.

- [ ] **Step 2: Write the failing tests**

Create `tests/classifier/test_task.py`:

```python
import json

import pytest

from h1.classifier.parse import PARSE_ERROR
from h1.classifier.task import build_samples, collaboration_pattern

_RECORD = {
    "record_type": "sample",
    "sample_id": "aaa",
    "conversation_hash": "h1",
    "shard": "train-00000-of-00041.parquet",
    "n_turns": 2,
    "primary_task_id": "3924",
    "primary_task_statement": "Prepare reports",
    "gwa_id": "4.A.1.a.1",
    "gwa_name": "Getting Information",
    "n_matched_tasks": 3,
    "model": "gpt-4o-mini",
    "timestamp": "2024-11-25 06:12:57",
    "toxic": False,
    "redacted": False,
    "draw_order": 0,
    "conversation": [
        {"role": "user", "content": "why does this work?"},
        {"role": "assistant", "content": "because"},
    ],
}


def _write_draw(tmp_path, records):
    path = tmp_path / "sample.jsonl"
    header = {"record_type": "header", "seed": 1, "n_selected": len(records)}
    lines = [json.dumps(header)] + [json.dumps(r) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_sample_id_comes_from_the_draw():
    samples = build_samples([_RECORD])
    assert samples[0].id == "aaa"


def test_sample_input_is_the_filled_prompt():
    sample = build_samples([_RECORD])[0]
    assert "why does this work?" in sample.input
    assert "Human: why does this work?" in sample.input
    assert "{conversation}" not in sample.input


def test_sample_metadata_carries_the_covariates():
    metadata = build_samples([_RECORD])[0].metadata
    assert metadata["gwa_id"] == "4.A.1.a.1"
    assert metadata["n_turns"] == 2
    assert "conversation" not in metadata


def _always(content: str):
    """mockllm custom_outputs: a callable, so every sample gets this output.

    An iterable would be consumed by the first sample and later ones would
    silently fall back to mockllm's default string.
    """
    from inspect_ai.model import ModelOutput

    def respond(*_args, **_kwargs):
        return ModelOutput.from_content(model="mockllm/model", content=content)

    return respond


def _run(tmp_path, records, content):
    from inspect_ai import eval

    return eval(
        collaboration_pattern(
            sample_path=_write_draw(tmp_path, records), expected_sha256=None
        ),
        model="mockllm/model",
        model_args={"custom_outputs": _always(content)},
        display="none",
        log_dir=str(tmp_path / "logs"),
    )[0]


def test_eval_records_a_parsed_label(tmp_path):
    """End to end through Inspect with a stubbed model. No network."""
    log = _run(
        tmp_path,
        [_RECORD],
        "<thinking>the user asks why</thinking><answer>Learning</answer>",
    )
    score = next(iter(log.samples[0].scores.values()))
    assert score.value == "Learning"
    assert score.answer == "Learning"
    assert score.metadata["thinking"] == "the user asks why"


def test_eval_records_a_parse_error_without_calling_it_none(tmp_path):
    log = _run(tmp_path, [_RECORD], "I think it is probably Learning, honestly.")
    score = next(iter(log.samples[0].scores.values()))
    assert score.value == PARSE_ERROR
    assert score.value != "None"
    assert score.metadata["raw_completion"]


def test_every_sample_in_the_draw_is_classified(tmp_path):
    records = [dict(_RECORD, sample_id=f"s{i}", draw_order=i) for i in range(3)]
    log = _run(tmp_path, records, "<answer>Directive</answer>")
    assert len(log.samples) == 3
    assert {s.id for s in log.samples} == {"s0", "s1", "s2"}
    for sample in log.samples:
        assert next(iter(sample.scores.values())).value == "Directive"
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `uv run pytest tests/classifier/test_task.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.classifier.task'`

- [ ] **Step 4: Write the implementation**

Create `src/h1/classifier/task.py`:

```python
"""The Inspect task: one sample per transcript, AEI prompt verbatim.

Parsing lives in the scorer rather than in a solver so labels land in the eval
log's score column, where `inspect view` gives distribution and per-label
filtering for free.

The scorer records the label and asserts no correctness. There is no target:
the harness spec compares against each rater separately, with no adjudicated
gold standard, and that analysis belongs to the export component.
"""

from inspect_ai import Task, task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.scorer import Score, Target, scorer
from inspect_ai.solver import TaskState, generate

from h1.classifier.dataset import DRAW_PATH, DRAW_SHA256, load_draw, sample_metadata
from h1.classifier.parse import parse_label, parse_thinking
from h1.classifier.prompt import user_message
from h1.classifier.render import render_conversation


def build_samples(records: list[dict]) -> list[Sample]:
    """Draw records to Inspect samples, prompt already filled."""
    return [
        Sample(
            id=record["sample_id"],
            input=user_message(render_conversation(record["conversation"])),
            metadata=sample_metadata(record),
        )
        for record in records
    ]


@scorer(metrics=[])
def collaboration_pattern_scorer():
    """Record the label. Grades nothing — there is no gold standard."""

    async def score(state: TaskState, target: Target) -> Score:
        completion = state.output.completion
        label = parse_label(completion)
        return Score(
            value=label,
            answer=label,
            metadata={
                "thinking": parse_thinking(completion),
                "raw_completion": completion,
            },
        )

    return score


@task
def collaboration_pattern(sample_path=DRAW_PATH, expected_sha256=DRAW_SHA256) -> Task:
    """Classify every transcript in the frozen draw."""
    _, records = load_draw(sample_path, expected_sha256=expected_sha256)
    return Task(
        dataset=MemoryDataset(build_samples(records)),
        solver=generate(),
        scorer=collaboration_pattern_scorer(),
    )
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest tests/classifier/test_task.py -v`
Expected: PASS, 6 tests.

**Do not add `accuracy()` or any grading metric to the scorer.** There is no target to be accurate against, and a scorer that appears to grade invites someone to read its number as the H1 result. `metrics=[]` is verified to work on 0.3.252.

- [ ] **Step 6: Run the full suite**

Run: `uv run pytest -q`
Expected: all green, no warnings.

- [ ] **Step 7: Commit**

```bash
git add src/h1/classifier/task.py tests/classifier/test_task.py
git commit -m "feat: Inspect task recording collaboration-pattern labels"
```

---

### Task 8: CLI and runbook

**Files:**
- Create: `src/h1/classifier/cli.py`
- Create: `tests/classifier/test_cli.py`
- Create: `docs/superpowers/notes/classifier-runbook.md`
- Modify: `pyproject.toml` (add the `[project.scripts]` entry)

**Interfaces:**
- Consumes: everything above.
- Produces: `main(argv=None) -> int`, console script `h1-classify`.

- [ ] **Step 1: Write the failing tests**

Create `tests/classifier/test_cli.py`:

```python
import json

import pytest

from h1.classifier.cli import main

_RECORD = {
    "record_type": "sample",
    "sample_id": "aaa",
    "conversation_hash": "h1",
    "shard": "s",
    "n_turns": 2,
    "primary_task_id": "3924",
    "primary_task_statement": "Prepare reports",
    "gwa_id": "4.A.1.a.1",
    "gwa_name": "Getting Information",
    "n_matched_tasks": 3,
    "model": "gpt-4o-mini",
    "timestamp": "2024-11-25 06:12:57",
    "toxic": False,
    "redacted": False,
    "draw_order": 0,
    "conversation": [{"role": "user", "content": "why?"}],
}


def _write_draw(tmp_path, n=1):
    path = tmp_path / "sample.jsonl"
    records = [dict(_RECORD, sample_id=f"s{i}", draw_order=i) for i in range(n)]
    header = {"record_type": "header", "seed": 1, "n_selected": n}
    path.write_text(
        "\n".join([json.dumps(header)] + [json.dumps(r) for r in records]) + "\n",
        encoding="utf-8",
    )
    return path


def _always(content: str):
    from inspect_ai.model import ModelOutput

    def respond(*_args, **_kwargs):
        return ModelOutput.from_content(model="mockllm/model", content=content)

    return respond


def _argv(tmp_path, draw, **overrides):
    args = [
        "--sample", str(draw),
        "--out", str(tmp_path / "classifier_labels.jsonl"),
        "--model", "mockllm/model",
        "--log-dir", str(tmp_path / "logs"),
        "--no-verify-hash",
    ]
    for key, value in overrides.items():
        args += [f"--{key.replace('_', '-')}", str(value)]
    return args


def _run(tmp_path, content, **overrides):
    """Drive main() with a stubbed model injected, not a CLI flag."""
    draw = _write_draw(tmp_path)
    return main(
        _argv(tmp_path, draw, **overrides),
        model_args={"custom_outputs": _always(content)},
    )


def test_writes_labels_and_exits_zero(tmp_path):
    assert _run(tmp_path, "<answer>Learning</answer>") == 0
    lines = (tmp_path / "classifier_labels.jsonl").read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    record = json.loads(lines[1])
    assert header["record_type"] == "header"
    assert header["prompt_version"]
    assert header["renderer_version"]
    assert header["draw_sha256"]
    assert record["label"] == "Learning"
    assert record["sample_id"] == "s0"


def test_exits_non_zero_when_parse_failures_exceed_the_threshold(tmp_path):
    assert _run(tmp_path, "no tags at all") == 1


def test_the_label_file_is_still_written_when_the_run_is_rejected(tmp_path):
    """Exit 1 means 'do not import this', not 'there is nothing to diagnose'."""
    _run(tmp_path, "no tags at all")
    lines = (tmp_path / "classifier_labels.jsonl").read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[1])
    assert record["label"] == "parse_error"
    assert record["raw_completion"] == "no tags at all"


def test_a_high_threshold_tolerates_the_failures(tmp_path):
    assert _run(tmp_path, "no tags at all", threshold=1.0) == 0


def test_refuses_to_overwrite(tmp_path):
    _run(tmp_path, "<answer>Learning</answer>")
    with pytest.raises(FileExistsError):
        _run(tmp_path, "<answer>Learning</answer>")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/classifier/test_cli.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'h1.classifier.cli'`

- [ ] **Step 3: Write the implementation**

Create `src/h1/classifier/cli.py`:

```python
"""Run the classifier over the frozen draw and write its labels.

Driven programmatically rather than through `inspect eval` because the run has
post-processing: labels are written on the harness's schema, and the
parse-failure rate gates the exit code.
"""

import argparse
import sys

import inspect_ai

import h1
from h1.classifier.dataset import DRAW_PATH, DRAW_SHA256, file_sha256
from h1.classifier.output import run_header, write_labels
from h1.classifier.parse import PARSE_ERROR
from h1.classifier.prompt import prompt_version
from h1.classifier.render import RENDERER_VERSION
from h1.classifier.report import DEFAULT_THRESHOLD, format_report, parse_error_report
from h1.classifier.task import collaboration_pattern


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Classify the frozen draw with the verbatim AEI prompt."
    )
    parser.add_argument("--sample", default=str(DRAW_PATH), help="frozen draw jsonl")
    parser.add_argument("--out", required=True, help="classifier_labels.jsonl to write")
    parser.add_argument("--model", required=True, help="Inspect model id")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--log-dir", default="logs", help="Inspect .eval log directory")
    parser.add_argument(
        "--no-verify-hash",
        action="store_true",
        help="skip the frozen-draw hash check (fixtures and dry runs only)",
    )
    return parser


def main(argv=None, model_args=None) -> int:
    """`model_args` is an injection seam for tests; there is no CLI flag for it."""
    args = _parser().parse_args(argv)
    expected = None if args.no_verify_hash else DRAW_SHA256

    # eval() has no `temperature` parameter; it reaches GenerateConfig via **kwargs
    # and is recorded at log.plan.config.temperature.
    logs = inspect_ai.eval(
        collaboration_pattern(sample_path=args.sample, expected_sha256=expected),
        model=args.model,
        model_args=model_args or {},
        temperature=args.temperature,
        display="none",
        log_dir=args.log_dir,
    )
    log = logs[0]

    records = []
    for sample in log.samples:
        score = next(iter(sample.scores.values()))
        records.append(
            {
                "sample_id": sample.id,
                "label": score.value,
                "model_id": log.eval.model,
                "prompt_version": prompt_version(),
                "run_id": log.eval.run_id,
                "thinking": score.metadata.get("thinking"),
                "raw_completion": (
                    score.metadata.get("raw_completion")
                    if score.value == PARSE_ERROR
                    else None
                ),
                # carried for the report, not written to the file
                "n_turns": sample.metadata["n_turns"],
                "gwa_id": sample.metadata["gwa_id"],
            }
        )

    report = parse_error_report(records, threshold=args.threshold)
    print(format_report(report), file=sys.stderr)

    header = run_header(
        model_id=log.eval.model,
        model_params={"temperature": args.temperature},
        prompt_version=prompt_version(),
        renderer_version=RENDERER_VERSION,
        run_id=log.eval.run_id,
        draw_sha256=file_sha256(args.sample),
        inspect_version=inspect_ai.__version__,
        h1_version=h1.__version__,
    )
    write_labels(args.out, header, records)

    if report["over_threshold"]:
        print(
            f"parse_error rate {report['rate']:.1%} exceeds "
            f"{report['threshold']:.1%}; do not trust this run",
            file=sys.stderr,
        )
        return 1
    return 0


def cli() -> None:
    raise SystemExit(main())
```

Note: `records` carries `n_turns` and `gwa_id` for the report, and `write_labels` passes them through into the file. That is harmless — they are additive fields the importer ignores, and having the covariates beside the label makes the file self-contained for diagnosis.

- [ ] **Step 4: Add the console script**

In `pyproject.toml`, after the `[project]` table:

```toml
[project.scripts]
h1-classify = "h1.classifier.cli:cli"
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest tests/classifier/test_cli.py -v`
Expected: PASS, 7 tests.

**Deviation from the literal `cli.py` above, made during implementation.** Two failure modes
the plan's version does not survive, both found by running the smoke test:

- A sample whose `generate()` failed reaches the log with an **empty `scores` dict**, so
  `next(iter(sample.scores.values()))` raises a bare `StopIteration` and the run writes
  nothing at all. One context-window overflow on the long tail would discard a whole
  296-sample frontier-model run. Scoreless samples are now skipped, named on stderr as eval
  failures explicitly *not* `parse_error` (spec §9 keeps transport failures out of the label
  vocabulary), and fail the run.
- Inspect **abandons an eval early** once enough samples error, returning a short log and no
  exception — a 296-sample draw returned a 27-sample log. The sample count is now compared
  against the draw, and a shortfall fails the run on its own, because spec §5.1 classifies
  the full draw and a short label file is otherwise indistinguishable from a complete one.

Both messages print before the `parse_error` report, whose denominator counts only scored
samples and therefore reads `0/0 (0.0%)` on a badly failed run. Spec §9 records all three.

- [ ] **Step 6: Run the full suite**

Run: `uv run pytest -q`
Expected: all green, no warnings.

- [ ] **Step 7: Write the runbook**

> The copy below seeded `docs/superpowers/notes/classifier-runbook.md`, which is now the live
> document and has since grown sections this copy does not have (the exit conditions, the
> smoke test's network requirement, the OpenRouter routing caveat). Read the notes file, not
> this block.

Create `docs/superpowers/notes/classifier-runbook.md`:

```markdown
# Classifier run — runbook

Produces `classifier_labels.jsonl` for the reveal phase (harness spec §5.2).

## Smoke test first

```bash
h1-classify --sample out/sample.jsonl --out /tmp/smoke.jsonl \
    --model mockllm/model --threshold 1.0
```

Confirms wiring without spending tokens. `mockllm` returns a fixed string that
does not parse, so every label comes back `parse_error` — `--threshold 1.0` is
what stops that from exiting non-zero. A clean exit here means the draw
loaded, the prompt filled, and the writer ran; it says nothing about label
quality. Delete the output afterwards; the writer refuses to overwrite.

## The real run

```bash
export OPENROUTER_API_KEY=...
h1-classify \
    --sample out/sample.jsonl \
    --out out/classifier_labels__openrouter-anthropic-claude-sonnet-5__<prompt_version>.jsonl \
    --model openrouter/anthropic/claude-sonnet-5
```

296 samples, each producing a `<thinking>` block. Inspect parallelizes.

Exit code 1 means the parse-failure rate exceeded 5%. **Do not import a run
that exited non-zero.** Read the breakdown on stderr first: a flat failure
distribution is a nuisance, one concentrated in the high turn-count buckets is
a bias, because the long tail is where `Task Iteration` and `Feedback Loop`
live.

`<prompt_version>` is the 12 hex characters `h1-classify` prints in the header;
`uv run python -c "from h1.classifier.prompt import prompt_version;
print(prompt_version())"` gives it up front. The filename is a convenience — the
header inside the file is authoritative and no tool parses the path — but with
several judge models the alternative is N files called
`classifier_labels.jsonl`, told apart only by a directory a human picked.

## More than one judge model

Run `h1-classify` once per model, to one file each. The database holds them all:
`classifier_labels` is keyed `(sample_id, run_id)` with the run's provenance in
`classifier_runs` (classifier spec section 8.3).

Two things to fix **before** the first run, not after:

- **The model list is pre-registered.** Adding a judge once you have seen the
  others disagree with the raters, and reporting the one that agrees best, is
  model shopping.
- **The instrument is held fixed.** Do not edit the prompt asset between runs.
  `prompt_version` and `renderer_version` are in every header precisely so a
  comparison can prove it, and a difference there reads as a model effect while
  being nothing of the sort.

Each run has its own parse-failure set, so each has its own effective *n*, and a
judge-vs-judge comparison runs over the intersection. Report that number — it is
smaller than either run's own.

Judge-vs-judge needs no rater time and no reveal phase: two label files and
`sample_id` are enough.

A weaker judge fails to parse more often, so the threshold can reject one arm of
a sweep while the others pass. That is the guard working — but note the runs are
then not equally powered, and the samples the weak judge lost are plausibly the
hard ones.

## Before importing into ratings.sqlite

The importer is not built yet. When it is, five rules from the classifier spec
section 8 apply:

1. **Skip `parse_error` rows.** `classifier_labels.label` is `NOT NULL` and the
   reveal screen renders whatever it finds; asking a rater whether
   `parse_error` is the best categorization has no meaningful answer. Skipping
   composes with the existing gate — a sample with no row is refused for phase
   2 automatically. Report how many were skipped; they leave the phase-2
   denominator.
2. **Import after the blind phase finishes.** Blinding makes a mid-phase import
   safe and is tested, but there is no gain in spending that guarantee.
3. **Many runs per database, one revealed.** `classifier_labels` is keyed
   `(sample_id, run_id)`, so every judge model can be stored. Phase 2 shows one
   label, and which run that is goes in `run_config['reveal_run_id']`, immutable
   once set. It is a pre-registration decision, fixed before rating: choosing
   after seeing the labels lets the comparator be picked for a favourable
   number, and with five judges stored that is a five-way choice.
4. **Do not filter `None` labels.** Asking whether `None` was the best
   categorization is a question the prompt's own "use `None` liberally"
   instruction invites. Dropping those items restricts adequacy to the
   classifier's confident cases and inflates it.
5. **Check the file against itself and the store.** The header's `draw_sha256`
   must equal `run_config['sample_sha256']` — labels for conversations that are
   not in this database are unjoinable, not merely incomparable. Every record's
   `model_id` and `prompt_version` must equal the header's; a disagreement means
   the file was hand-edited or two runs were concatenated, and the importer
   refuses it rather than picking a winner.

## Provenance

The header line records `model_id`, `prompt_version`, `renderer_version`,
`run_id`, and the SHA-256 of the draw it ran against — it is exactly the
`classifier_runs` row. `run_id` joins back to the Inspect `.eval` log under
`logs/`, which holds the full prompt and completion per sample, and is what
distinguishes one judge's labels from another's in both the file and the
database.
```

- [ ] **Step 8: Commit**

```bash
git add src/h1/classifier/cli.py tests/classifier/test_cli.py \
        docs/superpowers/notes/classifier-runbook.md pyproject.toml
git commit -m "feat: h1-classify CLI and runbook"
```

---

## Out of scope, recorded for the reveal build

Not this plan's work, but the reveal phase is blocked on them and should not rediscover them:

- **The importer** that loads a label file into `ratings.sqlite`, honouring the five rules in the runbook.
- **`run_config['reveal_run_id']` has no enforcement yet.** The schema stores several judge runs (classifier spec section 8.3) and `run_config` is a plain key/value table, so nothing currently stops a second, conflicting `reveal_run_id` from being written. The immutability the spec requires belongs in the importer, alongside the `sample_sha256` and `batch_size` refusals `load_sample` already implements — copy that shape.
- **Phase 2 must filter on the revealed run.** The gate is `WHERE run_id = (SELECT value FROM run_config WHERE key = 'reveal_run_id')`. A phase-2 query that forgets it will return several rows per sample and silently show whichever the database returns first.
- **`agreement_report` filters on a non-null `label`**, so it returns nothing for a reveal-phase call, which records `adequacy` and no label (`h1-implementation-decisions.md`, known limitation 2). Fix it when phase 2 is built, not on discovering it — the failure is silent, and the natural moment to notice is after a rating sitting has already been spent.
- **No test exercises the `phase` dimension** anywhere in the harness.
- **H1 spec §1.3 and §5.3 are stale.** They call the six-label set a divergence from the paper's five-label prompt requiring pre-registration disclosure. `None` is in the paper's prompt. The implementation already follows the corrected reading; only the spec text lags.

## Self-Review

**Spec coverage.** Classifier spec §4 → Task 1. §4.2 single-source test → Task 1 Step 4. §4.3 rendering and newline preservation → Task 2. §5.1 loader, header skip, hash, metadata → Task 4. §5.1 full-draw coverage → Task 7 (no `--limit`). §5.2 solver → Task 7. §5.3 scorer, canonical casing, `parse_error` outside `LABELS` → Task 3 and Task 7. §6.1 record schema → Task 5. §6.2 run header → Task 5 and Task 8. §6.3 one file per run, named for it → runbook, Task 8 Step 7. §7 invariant → Task 3 and Task 6. §8 reveal-phase consequences → runbook, Task 8 Step 7. §8.3 multi-judge schema → already landed in `src/h1/db.py`, see Baseline. §8.6 cross-run comparability → runbook. §9 error handling → Tasks 4, 5, 6, 8. §10 testing → every task. §11 `inspect-ai` dependency → Task 1 Step 1.

**Not implemented by design:** §8.5's two harness defects, the importer, `reveal_run_id` enforcement, and the judge-vs-judge analysis — all listed above as out of scope, and all belonging to the reveal build or the export component.

**Type consistency.** `parse_label`/`parse_thinking`/`PARSE_ERROR` are used identically in Tasks 3, 7, 8. `load_draw(path, expected_sha256=...)` keeps that keyword in Tasks 4, 7, 8. `run_header` keyword arguments in Task 5 match the call in Task 8. `TABLE_COLUMNS` is defined once in Task 5. `RENDERER_VERSION` is defined in Task 2 and consumed in Task 8. `build_samples` and `collaboration_pattern` signatures match between Task 7's implementation and Task 8's call.
