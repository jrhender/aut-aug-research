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
