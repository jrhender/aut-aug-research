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
