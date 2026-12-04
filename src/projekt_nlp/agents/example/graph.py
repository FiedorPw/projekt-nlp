"""Example agent: a guided tour of the LangGraph mechanisms the real strategies use.

A miniature of strategy SL on a hard-coded paragraph:

    START -> extract -> check --(quotes not found, loop budget left)--> extract
                           \\--(all quotes verified or budget spent)--> END

Not part of the experiment. Doubles as an end-to-end smoke test: Anthropic key, model name from
config.yaml, structured output into the Pydantic contract, LangSmith tracing.

    uv run example
    uv run example --break-quote   # force one loop
    uv run example --mermaid       # print the graph

Numbered comments (1)...(9) mark one mechanism each; read them in order.
"""

import re
import sys
import time

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from projekt_nlp.config import Config, load_config
from projekt_nlp.contract import (
    AgentName,
    Constraint,
    Feedback,
    IssueType,
    Status,
    StepTrace,
    Strategy,
)
from projekt_nlp.llm import make_model
from projekt_nlp.state import RunState
from projekt_nlp.tracing import check_env, flush, run_config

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
np. "§ 12 ust. 2 pkt 1". Ustaw status "unverified", scope "szczegolowe", extracted_by "ekstrakcji".
Powierzchnie i PBC podawaj w %, wysokość w m, intensywność jako "wskaznik".

{text}"""

FEEDBACK_PROMPT = """

Krytyk odrzucił poprzednią odpowiedź. Popraw wskazane parametry, cytując uchwałę dosłownie:
{items}"""


class Extraction(BaseModel):
    constraints: list[Constraint]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def build_graph(cfg: Config, break_quote: bool = False):
    # Structured output: the model must answer with JSON matching the Pydantic schema, which is
    # then validated by the contract (quote/section required, units fixed per parameter, ...).
    model = make_model(cfg.models.experiment).with_structured_output(
        Extraction, method="json_schema", include_raw=True
    )
    max_iter = cfg.limits.max_critic_iterations

    # (1) STATE. The graph carries one shared object, `RunState` (state.py). Nodes never call
    #     each other: they read the state and return an update. That is how our agents
    #     "communicate", and why every exchange is a typed, validated object.

    # (2) NODE = plain function `state -> dict`. The dict holds ONLY the fields the node owns;
    #     LangGraph merges it into the state. Here: the Extraction agent.
    def extract(state: RunState) -> dict:
        prompt = PROMPT.format(text=SAMPLE_TEXT)
        if state.feedback:  # (6) second pass of the loop: the Critic's remarks go into the prompt
            items = "\n".join(f"- {f.parameter.value}: {f.evidence}" for f in state.feedback)
            prompt += FEEDBACK_PROMPT.format(items=items)

        t0 = time.perf_counter()
        out = model.invoke(prompt)  # (8) traced automatically as a child run of this node
        if out["parsing_error"]:
            raise out["parsing_error"]
        constraints = out["parsed"].constraints

        if break_quote and state.iteration == 0 and constraints:
            # Simulated hallucination, so the loop below can be seen in action.
            constraints[0] = constraints[0].model_copy(update={"quote": "cytat, którego nie ma w uchwale"})

        usage = out["raw"].usage_metadata or {}
        step = StepTrace(
            agent=AgentName.EKSTRAKCJI,
            iteration=state.iteration,
            llm_calls=1,
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
            duration_s=time.perf_counter() - t0,
        )
        # (3) REDUCERS. `extracted` and `steps` are declared `Annotated[list, operator.add]`, so
        #     this list is APPENDED to what is already there; fields without a reducer
        #     (`reviewed`, `feedback`, `iteration`) are overwritten. Appending is what lets two
        #     extractors run in parallel (strategy P) and keeps the history of loop passes (SL).
        return {"extracted": constraints, "steps": [step]}

    # A second node, deterministic: stage 1 of the Critic (verify_quote) without the LLM part.
    def check(state: RunState) -> dict:
        t0 = time.perf_counter()
        # `extracted` holds every pass (append-only), so the latest answer per parameter wins.
        latest = {(c.parameter, c.applies_to): c for c in state.extracted}.values()
        text = _norm(SAMPLE_TEXT)

        reviewed, feedback = [], []
        for c in latest:
            if c.status is Status.MISSING or (c.quote and _norm(c.quote) in text):
                status = Status.MISSING if c.status is Status.MISSING else Status.VERIFIED
                reviewed.append(c.model_copy(update={"status": status}))
            else:
                feedback.append(
                    Feedback(
                        parameter=c.parameter,
                        applies_to=c.applies_to,
                        issue_type=IssueType.BRAK_CYTATU,
                        evidence=f"cytat nie występuje w uchwale: {c.quote!r}",
                        target_agent=AgentName.EKSTRAKCJI,
                    )
                )
        step = StepTrace(
            agent=AgentName.KRYTYK, iteration=state.iteration, duration_s=time.perf_counter() - t0
        )
        return {"reviewed": reviewed, "feedback": feedback, "iteration": state.iteration + 1, "steps": [step]}

    # (5) CONDITIONAL EDGE. A router reads the state and returns the name of the next node.
    #     The flow is decided by code, not by the model (deterministic orchestration).
    def route(state: RunState) -> str:
        # (6) LOOP GUARD. `iteration` counts Critic passes; `max_critic_iterations` caps the
        #     loop. `recursion_limit` in run_config() is the second, graph-wide safety net.
        if state.feedback and state.iteration <= max_iter:
            return "extract"
        return END

    # (4) GRAPH = nodes + edges. Swapping only this wiring gives strategies B, S, P and SL on
    #     the same nodes. Parallelism (P) is just two edges leaving one node.
    g = StateGraph(RunState)
    g.add_node("extract", extract)
    g.add_node("check", check)
    g.add_edge(START, "extract")
    g.add_edge("extract", "check")
    g.add_conditional_edges("check", route, ["extract", END])

    # (7) COMPILE turns the description into a Runnable with invoke / stream / batch.
    return g.compile()


def main() -> None:
    cfg = load_config()
    graph = build_graph(cfg, break_quote="--break-quote" in sys.argv)

    if "--mermaid" in sys.argv:
        print(graph.get_graph().draw_mermaid())
        return

    check_env()
    # (8) TRACING. With LANGSMITH_* in the environment nothing else is needed: each node,
    #     model call and router decision becomes a run in LangSmith. run_config() adds the root
    #     run name, tags and metadata used to filter runs by strategy, parcel and prompt.
    config = run_config(Strategy.SL, "example", cfg, run_name="example-SL", tags=["example"])

    # (9) STREAM. "updates" yields what each node returned, as it happens; "values" yields the
    #     full state after each step (the last one is the final state). invoke() = only the end.
    final: dict = {}
    try:
        for mode, chunk in graph.stream({"parcel_id": "example"}, config, stream_mode=["updates", "values"]):
            if mode == "updates":
                for node, update in chunk.items():
                    print(f"[{node}] wrote: {', '.join(sorted(update))}")
            else:
                final = chunk
    finally:
        flush()  # traces upload in the background; a short script would exit before they land

    state = RunState.model_validate(final)
    print()
    for c in state.reviewed:
        value = c.value if c.value is not None else c.value_text
        print(
            f"{c.parameter.value:<18} {value!s:>8} {c.unit.value if c.unit else '':<10} {c.status.value:<9} {c.section}"
        )
    tokens = sum(s.input_tokens + s.output_tokens for s in state.steps)
    print(f"\nCritic passes: {state.iteration}, open feedback: {len(state.feedback)}, tokens: {tokens}")


if __name__ == "__main__":
    main()
