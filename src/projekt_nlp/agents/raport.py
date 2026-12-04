"""Agent Raportu: calls the PUM calculator and assembles the parcel card.

Input are the reviewed constraints only. The calculator does the arithmetic; the agent writes
open issues for a human (missing, conflicting, assumptions).

Writes: `report`, `steps`.
"""

from projekt_nlp.contract import Report, StepTrace
from projekt_nlp.state import RunState


def raport(state: RunState) -> dict:
    # TODO: compute_site_yield() as a tool over state.reviewed, build Report with RunTrace
    report: Report = ...
    step: StepTrace = ...
    raise NotImplementedError
    return {"report": report, "steps": [step]}
