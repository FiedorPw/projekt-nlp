"""Agent Ekstrakcji: planning parameters per zone, each with a verbatim quote and section.

Gets only the paragraphs returned by BM25 (zone symbol + keywords), never the whole resolution.
In strategy P two instances run in parallel, one per `Scope`; in SL it receives the Critic's
`feedback` and fixes only the fields it points at.

Writes: `extracted` (append), `steps`.
"""

from projekt_nlp.contract import Constraint, Scope, StepTrace
from projekt_nlp.state import RunState


def ekstrakcja(state: RunState, scope: Scope | None = None) -> dict:
    # TODO: BM25 retrieval for state.context.zones, LLM with structured output -> Constraint[]
    #       scope=None: both general and detailed provisions (strategies S, SL)
    constraints: list[Constraint] = ...
    step: StepTrace = ...
    raise NotImplementedError
    return {"extracted": constraints, "steps": [step]}
