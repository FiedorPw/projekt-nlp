"""Krytyk: verifies extracted constraints and assigns statuses.

Two stages, in this order:
1. deterministic `verify_quote()`: the quote exists in the resolution and contains the value;
2. LLM review: missed exceptions, cross-references, general provisions, conflicts, units.

Merges the outputs of parallel extractors (P) and marks disagreements as `conflicting`.

Writes: `reviewed`, `feedback`, `iteration`, `steps`.
"""

from projekt_nlp.contract import Constraint, Feedback, StepTrace
from projekt_nlp.state import RunState


def krytyk(state: RunState) -> dict:
    # TODO: stage 1 verify_quote() on state.extracted, stage 2 LLM review
    reviewed: list[Constraint] = ...
    feedback: list[Feedback] = ...
    step: StepTrace = ...
    raise NotImplementedError
    return {
        "reviewed": reviewed,
        "feedback": feedback,
        "iteration": state.iteration + 1,
        "steps": [step],
    }
