"""Smoke test: one-node baseline graph (strategy B) on a hard-coded plan fragment.

Checks that the Anthropic key, the model name from config.yaml, structured output into the
Pydantic contract and LangSmith tracing all work end to end. Not part of the experiment.

    uv run --env-file .env python -m projekt_nlp.smoke
"""

import time

from langchain.chat_models import init_chat_model
from langchain_core.tracers.langchain import wait_for_all_tracers
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from projekt_nlp.config import load_config
from projekt_nlp.contract import AgentName, Constraint, StepTrace, Strategy
from projekt_nlp.state import RunState

SAMPLE_TEXT = """\
§ 12. 1. Dla terenu oznaczonego na rysunku planu symbolem 1MW ustala się przeznaczenie
pod zabudowę mieszkaniową wielorodzinną.
2. Dla terenu, o którym mowa w ust. 1, ustala się:
1) maksymalną wysokość zabudowy: 25 m;
2) maksymalną intensywność zabudowy: 2,5;
3) maksymalną powierzchnię zabudowy: 40% powierzchni działki budowlanej;
4) minimalny udział powierzchni biologicznie czynnej: 25% powierzchni działki budowlanej.
"""

PROMPT = """Jesteś ekspertem od miejscowych planów zagospodarowania przestrzennego.
Wyodrębnij z poniższego fragmentu uchwały wszystkie parametry planistyczne dla strefy 1MW.
Dla każdego parametru podaj dosłowny cytat (quote) i odwołanie do paragrafu (section),
np. "§ 12 ust. 2 pkt 1". Ustaw status "verified", scope "szczegolowe", extracted_by "baseline".
Powierzchnie i PBC podawaj w %, wysokość w m, intensywność jako "wskaznik".

{text}"""


class Extraction(BaseModel):
    constraints: list[Constraint]


def build_graph():
    cfg = load_config()
    m = cfg.models.experiment
    kwargs = {"max_tokens": m.max_tokens}
    if m.temperature is not None:
        kwargs["temperature"] = m.temperature
    model = init_chat_model(m.name, **kwargs).with_structured_output(
        Extraction, method="json_schema", include_raw=True
    )

    def baseline(state: RunState) -> dict:
        t0 = time.perf_counter()
        out = model.invoke(PROMPT.format(text=SAMPLE_TEXT))
        if out["parsing_error"]:
            raise out["parsing_error"]
        usage = out["raw"].usage_metadata or {}
        step = StepTrace(
            agent=AgentName.BASELINE,
            llm_calls=1,
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
            duration_s=time.perf_counter() - t0,
        )
        return {"extracted": out["parsed"].constraints, "steps": [step]}

    g = StateGraph(RunState)
    g.add_node("baseline", baseline)
    g.add_edge(START, "baseline")
    g.add_edge("baseline", END)
    return g.compile(), cfg


def main() -> None:
    graph, cfg = build_graph()
    try:
        result = graph.invoke(
            {"parcel_id": "smoke-test"},
            config={
                "run_name": "smoke-B",
                "tags": [Strategy.B.value, "smoke", cfg.prompt_version],
                "metadata": {
                    "strategy": Strategy.B.value,
                    "parcel_id": "smoke-test",
                    "prompt_version": cfg.prompt_version,
                    "model": cfg.models.experiment.name,
                },
            },
        )
    finally:
        # Tracing uploads in the background; without this the trace of a short script is lost.
        wait_for_all_tracers()

    for c in result["extracted"]:
        value = c.value if c.value is not None else c.value_text
        print(f"{c.parameter.value:<18} {value!s:>8} {c.unit.value if c.unit else '':<12} {c.section}")
    step = result["steps"][0]
    print(f"\ntokens in/out: {step.input_tokens}/{step.output_tokens}, {step.duration_s:.1f} s")


if __name__ == "__main__":
    main()
