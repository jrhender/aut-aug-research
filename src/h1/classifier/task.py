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
