from datetime import datetime

import pytest
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from projekt_nlp.config import load_config
from projekt_nlp.contract import (
    ActRef,
    ActType,
    AgentName,
    Constraint,
    Parameter,
    PlanContext,
    PumScenario,
    Report,
    RunTrace,
    ScenarioName,
    Status,
    StepTrace,
    Strategy,
    Unit,
    ZoneShare,
)
from projekt_nlp.state import RunState

ZONE = "B2.5 MW/U"


def constraint(**overrides) -> Constraint:
    data = {
        "parameter": Parameter.MAX_WYSOKOSC,
        "applies_to": ZONE,
        "value": 14,
        "unit": Unit.M,
        "quote": "maksymalna wysokość zabudowy: 14 m",
        "section": "§ 12 ust. 3",
        "extracted_by": AgentName.EKSTRAKCJI,
    }
    return Constraint(**(data | overrides))


def missing(parameter: Parameter) -> Constraint:
    return Constraint(
        parameter=parameter, applies_to=ZONE, status=Status.MISSING, extracted_by=AgentName.EKSTRAKCJI
    )


def context() -> PlanContext:
    return PlanContext(
        parcel_id="146506_8.0308.94/1",
        parcel_area_m2=2000,
        resolution=ActRef(uchwala_id=125267, typ=ActType.PLAN),
        zones=[ZoneShare(teren_id=1, symbol=ZONE, overlap_m2=1400, share=0.7)],
    )


def trace() -> RunTrace:
    return RunTrace(
        run_id="r1",
        strategy=Strategy.S,
        model="anthropic:claude-sonnet-5-5",
        prompt_version="v1",
        temperature=0.0,
        parcel_id="146506_8.0308.94/1",
        started_at=datetime(2026, 12, 4, 12, 0),
        steps=[
            StepTrace(
                agent=AgentName.EKSTRAKCJI, llm_calls=2, input_tokens=1000, output_tokens=200, cost_usd=0.01
            ),
            StepTrace(
                agent=AgentName.KRYTYK, llm_calls=1, input_tokens=500, output_tokens=100, cost_usd=0.005
            ),
        ],
    )


def scenario(name: ScenarioName = ScenarioName.BAZOWY) -> PumScenario:
    return PumScenario(name=name, storey_height_m=3.0, pum_ratio=0.75, pum_m2=1500)


# --- Constraint -------------------------------------------------------------------------------


def test_valid_numeric_constraint_starts_unverified():
    assert constraint().status is Status.UNVERIFIED


def test_zero_is_a_value_not_missing():
    c = constraint(parameter=Parameter.MIN_PBC, value=0, unit=Unit.PROCENT)
    assert c.value == 0 and c.value is not None


def test_missing_must_not_carry_a_value_or_source():
    with pytest.raises(ValidationError, match="missing"):
        constraint(status=Status.MISSING)
    assert missing(Parameter.PARKING).value is None


def test_non_missing_needs_quote_and_section():
    with pytest.raises(ValidationError, match="quote and section"):
        constraint(quote=None)
    with pytest.raises(ValidationError, match="quote and section"):
        constraint(section="  ")


def test_numeric_parameter_requires_its_canonical_unit():
    with pytest.raises(ValidationError, match="must be given in '%'"):
        constraint(parameter=Parameter.MAX_POW_ZABUDOWY, value=0.35, unit=Unit.WSKAZNIK)
    with pytest.raises(ValidationError, match="value is required"):
        constraint(value=None, unit=None, value_text="czternaście metrów")


def test_text_parameter_accepts_text_only():
    c = constraint(parameter=Parameter.DACH, value=None, unit=None, value_text="dachy płaskie")
    assert c.value is None
    with pytest.raises(ValidationError, match="value or value_text"):
        constraint(parameter=Parameter.DACH, value=None, unit=None)


def test_unknown_field_is_rejected():
    with pytest.raises(ValidationError):
        constraint(confidence=0.9)


# --- PlanContext ------------------------------------------------------------------------------


def test_context_without_data_must_report_gaps():
    with pytest.raises(ValidationError, match="gaps"):
        PlanContext(parcel_id="x", parcel_area_m2=100)
    assert PlanContext(parcel_id="x", parcel_area_m2=100, gaps=["brak planu"]).zones == []


def test_zone_shares_cannot_exceed_parcel():
    zones = [ZoneShare(teren_id=i, symbol=f"{i}MW", overlap_m2=700, share=0.7) for i in (1, 2)]
    with pytest.raises(ValidationError, match="more than the parcel"):
        PlanContext(
            parcel_id="x", parcel_area_m2=1000, resolution=ActRef(uchwala_id=1, typ=ActType.PLAN), zones=zones
        )


# --- PumScenario, RunTrace, Report ------------------------------------------------------------


def test_scenario_has_a_number_or_a_reason_never_both():
    PumScenario(
        name=ScenarioName.BAZOWY,
        storey_height_m=3,
        pum_ratio=0.75,
        no_result_reason="brak intensywności i wysokości",
    )
    with pytest.raises(ValidationError, match="exactly one"):
        PumScenario(name=ScenarioName.BAZOWY, storey_height_m=3, pum_ratio=0.75)
    with pytest.raises(ValidationError, match="exactly one"):
        PumScenario(
            name=ScenarioName.BAZOWY, storey_height_m=3, pum_ratio=0.75, pum_m2=10, no_result_reason="x"
        )


def test_trace_totals():
    t = trace()
    assert (t.llm_calls, t.input_tokens, t.output_tokens) == (3, 1500, 300)
    assert t.cost_usd == pytest.approx(0.015)


def test_report_rejects_unreviewed_constraints():
    with pytest.raises(ValidationError, match="without review"):
        Report(context=context(), constraints=[constraint()], scenarios=[scenario()], trace=trace())


def test_report_rejects_duplicate_scenarios():
    with pytest.raises(ValidationError, match="duplicate"):
        Report(context=context(), constraints=[], scenarios=[scenario(), scenario()], trace=trace())


def test_report_json_round_trip():
    report = Report(
        context=context(),
        constraints=[constraint(status=Status.VERIFIED), missing(Parameter.PARKING)],
        scenarios=[scenario()],
        trace=trace(),
    )
    assert Report.model_validate_json(report.model_dump_json()) == report
    assert [c.parameter for c in report.missing] == [Parameter.PARKING]
    assert report.conflicting == []


# --- RunState in LangGraph --------------------------------------------------------------------


def test_parallel_extractors_append_to_state():
    """Two nodes running in the same step (strategy P) must both land in `extracted`."""

    def general(state: RunState) -> dict:
        return {"extracted": [constraint(parameter=Parameter.MIN_PBC, value=40, unit=Unit.PROCENT)]}

    def detailed(state: RunState) -> dict:
        return {"extracted": [constraint()], "steps": [StepTrace(agent=AgentName.EKSTRAKCJI, llm_calls=1)]}

    graph = StateGraph(RunState)
    graph.add_node("general", general)
    graph.add_node("detailed", detailed)
    for node in ("general", "detailed"):
        graph.add_edge(START, node)
        graph.add_edge(node, END)

    result = graph.compile().invoke({"parcel_id": "x"})

    assert {c.parameter for c in result["extracted"]} == {Parameter.MIN_PBC, Parameter.MAX_WYSOKOSC}
    assert len(result["steps"]) == 1


# --- config.yaml ------------------------------------------------------------------------------


def test_config_loads_and_covers_all_scenarios():
    cfg = load_config()
    assert set(cfg.scenarios) == set(ScenarioName)
    assert cfg.models.annotation.name != cfg.models.experiment.name
    assert cfg.limits.max_critic_iterations == 2
