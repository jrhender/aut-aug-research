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
from h1.db import connect, ensure_assignments, next_sample, progress, revealed_label
from h1.labels import ADEQUACY, CONFIDENCES, LABELS, NONE, PATTERNS

_HERE = Path(__file__).parent
# The "commonmark" preset sets html=True, which passes raw HTML through
# verbatim. Transcripts are arbitrary public user text and are rendered with
# `| safe`, so raw HTML is disabled here: a <style> block could restyle or hide
# the decision panel, and a <script> could rewrite the radios or auto-submit,
# corrupting judgments without the rater noticing.
#
# breaks=True renders a single newline as <br>. Without it commonmark emits a
# soft break, browsers collapse it to a space, and 36% of the frozen draw
# (108/296, worst case 405 lines of unfenced Go) reaches the rater as one
# continuous paragraph. The rater is asked to judge how the human *structures*
# their requests while the classifier sees the raw newline-preserved string, so
# collapsing that structure is an instrument-fidelity defect, not cosmetics.
_md = MarkdownIt("commonmark", {"html": False, "breaks": True})

NONE_GUIDANCE = (
    "If you are unsure or there is not enough context to determine the most "
    "representative pattern, return 'None' as your answer. Use 'None' "
    "liberally---for only some conversations will this task be possible."
)

# Copied verbatim from Appendix A of the harness design spec (the AEI prompt
# reproduced from Appendix F.3), line wrapping removed and nothing else
# altered. The classifier receives these three sentences; before this they
# reached the classifier and not the rater. The third is a *decision
# procedure*, not framing: on a multi-pattern conversation the classifier
# applies "most frequently" while a rater left without it applies an unstated
# intuition, and the disagreement that follows is an artifact of the
# instrument (spec §5.3).
#
# The oddities "most appears most frequently" and "the user's response" are in
# the published prompt. The spec preserves them deliberately. DO NOT repair
# them: the rater must read the same words the classifier does, and a
# grammatical fix here is a silent paraphrase of the instrument.
RATING_INSTRUCTIONS = (
    "Focus on how the human structures their requests and engages with the "
    "AI assistant.",
    "Based on your analysis, identify which of the above is most "
    "representative of the user's response.",
    "If multiple patterns are present, select the one that is most appears "
    "most frequently.",
)

# Phase 2's question, worded from Appendix C's own description of the protocol
# AEI ran: raters assessed "whether the label assigned by our framework
# (Directive, Feedback Loop, Validation, Task Iteration, or Learning)
# represents the best categorization for each conversation". The clause
# "represents the best categorization" is theirs and is what makes the
# resulting number comparable to their 90.7%; a paraphrase like "is this label
# correct?" is a stricter question and would depress the figure for reasons
# that have nothing to do with the classifier. Pinned by test.
ADEQUACY_QUESTION = (
    "Does this label represent the best categorization for this conversation?"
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

# rate.html looks definitions up by pattern name, and Jinja renders a missing
# key as empty: drift between these two would silently blank every definition
# on the rating screen. Fail at import instead.
if set(PATTERN_DEFINITIONS) != set(PATTERNS):
    raise RuntimeError(
        "PATTERN_DEFINITIONS must cover h1.labels.PATTERNS exactly; got "
        f"{sorted(PATTERN_DEFINITIONS)} vs {sorted(PATTERNS)}"
    )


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
                "rating_instructions": RATING_INSTRUCTIONS,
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
        conn = connect(app.state.db_path)
        # judgments.sample_id has no foreign key and progress() counts
        # judgments without joining assignments, so an unassigned sample_id
        # would write an orphan row and inflate the rater's progress.
        assigned = conn.execute(
            "SELECT 1 FROM assignments"
            " WHERE rater_id = ? AND sample_id = ? AND phase = 'blind'",
            (rater_id, sample_id),
        ).fetchone()
        if assigned is None:
            raise HTTPException(404, f"not assigned to {rater_id!r}: {sample_id!r}")

        if unratable_reason is not None and not unratable_reason.strip():
            raise HTTPException(422, "unratable_reason must not be blank")
        if unratable_reason:
            unratable_reason = unratable_reason.strip()
            label, confidence = None, None
        else:
            if label not in LABELS:
                raise HTTPException(422, f"not a permitted label: {label!r}")
            if confidence not in CONFIDENCES:
                raise HTTPException(422, f"not a permitted confidence: {confidence!r}")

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

    @app.get("/reveal/{rater_id}")
    def show_reveal(request: Request, rater_id: str):
        conn = connect(app.state.db_path)
        try:
            ensure_assignments(conn, rater_id, "reveal")
        except ValueError as error:
            # The phase-2 gate, surfaced rather than swallowed: a reveal
            # sitting opened before the labels are registered must say why.
            raise HTTPException(409, str(error)) from error
        row = next_sample(conn, rater_id, "reveal")
        judged, total = progress(conn, rater_id, "reveal")
        if row is None:
            return templates.TemplateResponse(
                request, "done.html", {"rater_id": rater_id, "total": total}
            )

        label = revealed_label(conn, row["sample_id"])
        if label is None:
            # Unreachable: reveal assignments exist only for labelled samples.
            # Loud rather than a blank panel, because the rater would
            # otherwise be asked whether nothing was the best categorization.
            raise HTTPException(
                500, f"no revealed label for assigned sample {row['sample_id']!r}"
            )

        return templates.TemplateResponse(
            request,
            "reveal.html",
            {
                "rater_id": rater_id,
                "sample_id": row["sample_id"],
                "turns": _render_turns(row["conversation_json"]),
                "n_turns": row["n_turns"],
                # Exactly one label reaches the template. Other stored runs
                # are not fetched, so there is nothing here to leak.
                "classifier_label": label,
                "classifier_label_definition": PATTERN_DEFINITIONS.get(label),
                "adequacy_question": ADEQUACY_QUESTION,
                "pattern_definitions": PATTERN_DEFINITIONS,
                "none_label": NONE,
                "none_guidance": NONE_GUIDANCE,
                "rating_instructions": RATING_INSTRUCTIONS,
                "judged": judged,
                "total": total,
                "started_at": datetime.now(UTC).isoformat(),
            },
        )

    @app.post("/reveal/{rater_id}/{sample_id}")
    def submit_reveal(
        rater_id: str,
        sample_id: str,
        started_at: str = Form(...),
        adequacy: str | None = Form(None),
        note: str = Form(""),
    ):
        conn = connect(app.state.db_path)
        assigned = conn.execute(
            "SELECT 1 FROM assignments"
            " WHERE rater_id = ? AND sample_id = ? AND phase = 'reveal'",
            (rater_id, sample_id),
        ).fetchone()
        if assigned is None:
            raise HTTPException(404, f"not assigned to {rater_id!r}: {sample_id!r}")

        if adequacy not in ADEQUACY:
            raise HTTPException(422, f"not a permitted adequacy answer: {adequacy!r}")

        # Phase 2 records adequacy and no confidence, keeping it faithful to
        # Appendix C (spec §5.7). `label` stays NULL: the label on this row
        # would be the classifier's, not the rater's, and a phase-2 row with a
        # label is indistinguishable from a blind judgment to every reader.
        conn.execute(
            "INSERT INTO judgments (rater_id, sample_id, phase, adequacy, note,"
            " started_at, submitted_at, harness_version)"
            " VALUES (?, ?, 'reveal', ?, ?, ?, ?, ?)",
            (
                rater_id,
                sample_id,
                int(adequacy == "yes"),
                note,
                started_at,
                datetime.now(UTC).isoformat(),
                h1.__version__,
            ),
        )
        conn.commit()
        return RedirectResponse(f"/reveal/{rater_id}", status_code=303)

    return app


app = create_app(os.environ.get("H1_DB", "out/ratings.sqlite"))
