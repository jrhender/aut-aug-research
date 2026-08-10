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

# Phase 2's answers. Two, and no confidence scale: Appendix C's protocol is a
# yes/no adequacy check, and a third "unsure" option would be a different
# instrument producing a number that no longer sits beside 90.7%.
ADEQUACY = ("yes", "no")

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
