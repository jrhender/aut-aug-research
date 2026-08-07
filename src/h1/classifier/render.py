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
