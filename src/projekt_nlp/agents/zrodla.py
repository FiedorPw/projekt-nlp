"""Agent Źródeł: which plan applies to the parcel and what lies under it.

Reads from the snapshot: the plan in force, amendments, supervisory decisions and court rulings,
and the planning zones with their share of the parcel. Interprets which provisions stopped
applying. Reports missing data in `gaps` instead of returning an empty result.

Writes: `context`, `steps`.
"""

from projekt_nlp.contract import PlanContext, StepTrace
from projekt_nlp.state import RunState


def zrodla(state: RunState) -> dict:
    # TODO: query snapshot for state.parcel_id, LLM interprets amendments/rulings
    context: PlanContext = ...
    step: StepTrace = ...
    raise NotImplementedError
    return {"context": context, "steps": [step]}
