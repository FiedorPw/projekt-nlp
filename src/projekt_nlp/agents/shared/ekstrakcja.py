"""Agent Ekstrakcji: planning parameters per zone, each with a verbatim quote and section.

Gets only the fragments picked by BM25 for the zone (tools/retrieval.py), never the whole
resolution. One model call per residential zone. In strategy P two instances run in parallel,
one per `Scope`; in SL it receives the Critic's feedback and re-extracts only the zones it names.

Writes: `extracted` (append), `steps`.
"""

from pydantic import BaseModel, ValidationError

from projekt_nlp.agents.shared.deps import Deps, format_units
from projekt_nlp.contract import AgentName, Constraint, Scope, Status
from projekt_nlp.llm import Usage, load_prompt, structured
from projekt_nlp.state import RunState
from projekt_nlp.tools.calculator import RESIDENTIAL

SCOPE_TASK = {
    None: "Wyciągnij ustalenia szczegółowe dla terenu oraz ustalenia ogólne, które go dotyczą.",
    Scope.SZCZEGOLOWE: "Wyciągnij wyłącznie ustalenia szczegółowe zapisane dla tego terenu (scope: szczegolowe).",
    Scope.OGOLNE: "Wyciągnij wyłącznie ustalenia ogólne obowiązujące ten teren (scope: ogolne).",
}


class Extraction(BaseModel):
    constraints: list[Constraint]


def _normalize(c: Constraint, symbol: str, scope: Scope | None) -> Constraint | None:
    """Fields the model must not decide: zone, author, status (always reviewed later)."""
    data = c.model_dump() | {"applies_to": symbol, "extracted_by": AgentName.EKSTRAKCJI}
    if c.status is not Status.MISSING:
        data["status"] = Status.UNVERIFIED
    if scope is not None:
        data["scope"] = scope
    try:
        return Constraint.model_validate(data)
    except ValidationError:
        return None


def make_ekstrakcja(deps: Deps, scope: Scope | None = None):
    system = load_prompt(deps.cfg, "ekstrakcja")
    k = deps.cfg.limits.retrieval_top_k

    def ekstrakcja(state: RunState) -> dict:
        usage = Usage(AgentName.EKSTRAKCJI, iteration=state.iteration)
        ctx = state.context
        if ctx is None or ctx.resolution is None:
            return {"steps": [usage.step()]}

        index = deps.snap.index(deps.text_ids(ctx))
        feedback = [f for f in state.feedback if f.target_agent is AgentName.EKSTRAKCJI]
        zones = [z for z in ctx.zones if (z.kategoria or "") in RESIDENTIAL]
        if feedback:  # loop pass (SL): only zones the Critic complained about
            zones = [z for z in zones if any(f.applies_to == z.symbol for f in feedback)]

        out: list[Constraint] = []
        for z in zones:
            fragments = format_units(index.for_zone(z.symbol, scope, k))
            user = f"Teren: {z.symbol}\n{SCOPE_TASK[scope]}\n"
            if ctx.invalid_provisions:
                user += "\nPrzepisy, które nie obowiązują (pomiń je):\n" + "\n".join(
                    f"- {p}" for p in ctx.invalid_provisions
                )
            mine = [f for f in feedback if f.applies_to == z.symbol]
            if mine:
                user += "\nKrytyk odrzucił poprzednią odpowiedź. Popraw te parametry:\n" + "\n".join(
                    f"- {f.parameter.value} ({f.issue_type.value}): {f.evidence}" for f in mine
                )
            user += f"\n\nFragmenty uchwały:\n\n{fragments}"
            result = structured(deps.model, Extraction, system, user, usage)
            out += [c for c in (_normalize(c, z.symbol, scope) for c in result.constraints) if c]
        return {"extracted": out, "steps": [usage.step()]}

    return ekstrakcja
