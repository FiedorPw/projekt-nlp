"""Agent B (baseline): one agent with all tools does the whole task.

Same model, tools and contract as the multi-agent strategies, own prompt (adapted from the
existing GeoScan single-agent extraction). Returns the same `Report`.

Writes: `context`, `extracted`, `reviewed`, `report`, `steps`.
"""

from projekt_nlp.contract import Report, StepTrace
from projekt_nlp.state import RunState


def baseline(state: RunState) -> dict:
    # TODO: tool-calling agent (snapshot query, BM25, verify_quote, calculator) -> Report
    report: Report = ...
    step: StepTrace = ...
    raise NotImplementedError
    return {"report": report, "steps": [step]}
