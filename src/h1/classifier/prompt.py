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
