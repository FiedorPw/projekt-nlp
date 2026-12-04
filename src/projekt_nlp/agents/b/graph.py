"""Strategy B (baseline): one tool-calling agent does the whole task.

Same model, tools and contract as the multi-agent strategies, own prompt. The agent loop
(model -> tool -> model ...) is LangChain's `create_agent`, itself a small LangGraph graph,
running inside our `baseline` node. The parcel lookup is the same SQL the Sources agent uses;
reading amendments and rulings is left to the agent through the `akty_powiazane` tool.

Graph: baseline -> raport (the same deterministic report and calculator as S, P, SL).

Writes: `context`, `extracted`, `reviewed`, `feedback`, `steps`.
"""

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ValidationError

from projekt_nlp.agents.shared import Deps, make_raport
from projekt_nlp.agents.shared.deps import format_units
from projekt_nlp.config import Config
from projekt_nlp.contract import (
    ActType,
    AgentName,
    Constraint,
    Feedback,
    IssueType,
    Parameter,
    PlanContext,
    Scope,
    Status,
    Unit,
)
from projekt_nlp.llm import Usage, load_prompt
from projekt_nlp.state import RunState
from projekt_nlp.tools.calculator import RESIDENTIAL
from projekt_nlp.tools.verify import verify_quote, verify_text

AGENT_STEP_LIMIT = 60  # model + tool turns inside the agent loop


class Item(BaseModel):
    """Constraint fields without the contract's rules. The agent's final answer uses this loose
    shape (Claude 5.x cannot be forced to retry a tool call), and the contract is applied after."""

    parameter: Parameter
    applies_to: str
    value: float | None = None
    value_text: str | None = None
    unit: Unit | None = None
    scope: Scope | None = None
    quote: str | None = None
    section: str | None = None
    status: Status = Status.UNVERIFIED
    note: str | None = None


class BaselineOutput(BaseModel):
    constraints: list[Item]


def make_baseline(deps: Deps):
    cfg = deps.cfg
    system = load_prompt(cfg, "baseline")
    k, min_ratio = cfg.limits.retrieval_top_k, cfg.thresholds.quote_match_min_ratio

    def baseline(state: RunState) -> dict:
        usage = Usage(AgentName.BASELINE)
        d = deps.snap.parcel(state.parcel_id, cfg.thresholds.zone_share_min)
        ctx = PlanContext(
            parcel_id=state.parcel_id,
            parcel_area_m2=d.area_m2,
            plan_gml_id=d.plan_gml_id,
            plan_title=d.plan_title,
            resolution=d.resolution,
            related_acts=d.related_acts,
            zones=d.zones,
            gaps=d.gaps,
        )
        zones = [z.symbol for z in d.zones if (z.kategoria or "") in RESIDENTIAL]
        if ctx.resolution is None or not zones:
            return {"context": ctx, "steps": [usage.step()]}

        index = deps.snap.index(deps.text_ids(ctx))
        units = deps.units(ctx)

        @tool
        def szukaj(zapytanie: str) -> str:
            """Wyszukaj fragmenty uchwały (BM25) po słowach kluczowych i symbolu terenu."""
            return format_units(index.search(zapytanie, k)) or "brak wyników"

        @tool
        def paragraf(numer: str) -> str:
            """Przeczytaj cały paragraf uchwały o podanym numerze, np. "18"."""
            return (
                format_units([u for u in units if u.paragraph == numer.strip("§ .")])
                or "nie ma takiego paragrafu"
            )

        @tool
        def sprawdz_cytat(cytat: str, paragraf: str, wartosc: float | None = None) -> str:
            """Sprawdź, czy cytat występuje w uchwale i zawiera podaną wartość liczbową."""
            check = verify_text(cytat, paragraf, wartosc, units, min_ratio)
            return "OK" if check.ok else f"BŁĄD: {check.reason}"

        @tool
        def akty_powiazane() -> str:
            """Zmiany planu, rozstrzygnięcia nadzorcze i wyroki dotyczące uchwały, z początkiem treści."""
            acts = [a for a in ctx.related_acts if a.typ is not ActType.PLAN]
            if not acts:
                return "brak aktów powiązanych"
            return "\n\n".join(
                f"## {a.typ.value} {a.numer or ''} z {a.data_aktu}, wynik: {a.wynik}\n{deps.snap.text(a.uchwala_id)[:4000]}"
                for a in acts
            )

        agent = create_agent(
            deps.model,
            [szukaj, paragraf, sprawdz_cytat, akty_powiazane],
            system_prompt=system,
            response_format=BaselineOutput,
            name="agent_b",
        )
        task = (
            f"Działka {state.parcel_id}, plan: {ctx.plan_title}, uchwała {ctx.resolution.numer}.\n"
            f"Tereny mieszkaniowe pod działką: {', '.join(zones)}."
        )
        result = agent.invoke({"messages": [HumanMessage(task)]}, {"recursion_limit": AGENT_STEP_LIMIT})
        for m in result["messages"]:
            if isinstance(m, AIMessage):
                usage.add(m)

        # Guardrails the agent cannot opt out of: valid contract, known zone, checked quote.
        reviewed: list[Constraint] = []
        feedback: list[Feedback] = []
        for item in result["structured_response"].constraints:
            try:
                c = Constraint.model_validate(item.model_dump() | {"extracted_by": AgentName.BASELINE})
            except ValidationError as e:
                feedback.append(
                    Feedback(
                        parameter=item.parameter,
                        applies_to=item.applies_to,
                        issue_type=IssueType.BRAK_CYTATU,
                        evidence=f"odrzucone przez kontrakt: {e.errors()[0]['msg']}",
                        target_agent=AgentName.BASELINE,
                    )
                )
                continue
            if c.applies_to not in zones:
                continue
            check = verify_quote(c, units, min_ratio)
            if not check.ok:
                feedback.append(
                    Feedback(
                        parameter=c.parameter,
                        applies_to=c.applies_to,
                        issue_type=IssueType.BRAK_CYTATU,
                        evidence=f"{c.section}: {check.reason}",
                        target_agent=AgentName.BASELINE,
                    )
                )
                continue
            if c.status is Status.UNVERIFIED:
                c = c.model_copy(update={"status": Status.VERIFIED})
            reviewed.append(c)

        return {
            "context": ctx,
            "extracted": reviewed,
            "reviewed": reviewed,
            "feedback": feedback,
            "steps": [usage.step()],
        }

    return baseline


def build_graph(cfg: Config):
    deps = Deps(cfg)
    g = StateGraph(RunState)
    g.add_node("baseline", make_baseline(deps))
    g.add_node("raport", make_raport(deps))
    g.add_edge(START, "baseline")
    g.add_edge("baseline", "raport")
    g.add_edge("raport", END)
    return g.compile()
