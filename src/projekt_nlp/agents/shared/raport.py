"""Agent Raportu: runs the PUM calculator and assembles the parcel card (JSON + Markdown).

Deterministic for now: everything in the report follows from the reviewed constraints, the
calculator and the run metadata. (TODO: optional LLM summary of open issues for a human.)

Writes: `report`, `steps`.
"""

from datetime import UTC, datetime

from langchain_core.runnables import RunnableConfig

from projekt_nlp.agents.shared.deps import Deps
from projekt_nlp.contract import AgentName, Report, RunTrace, Status, Strategy
from projekt_nlp.llm import Usage
from projekt_nlp.state import RunState
from projekt_nlp.tools.calculator import compute_pum

ASSUMPTION = "Założenie: powierzchnia zabudowy ograniczona przez min(w_z, 1 − PBC) pomija utwardzenia terenu."


def make_raport(deps: Deps):
    cfg = deps.cfg

    def raport(state: RunState, config: RunnableConfig) -> dict:
        usage = Usage(AgentName.RAPORTU, iteration=state.iteration)
        ctx = state.context
        assert ctx is not None, "Agent Źródeł did not run"
        meta = config.get("metadata", {})

        constraints = [c for c in state.reviewed if c.status is not Status.UNVERIFIED]
        scenarios = compute_pum(ctx.zones, constraints, cfg.scenarios)

        issues = list(ctx.gaps)
        issues += [f"Nie obowiązuje: {p}" for p in ctx.invalid_provisions]
        issues += [
            f"{f.applies_to} / {f.parameter.value} ({f.issue_type.value}): {f.evidence}"
            for f in state.feedback
        ]
        issues += [
            f"{c.applies_to} / {c.parameter.value}: {c.note}"
            for c in constraints
            if c.status is Status.CONFLICTING
        ]
        issues += sorted({f"PUM: {s.no_result_reason}" for s in scenarios if s.no_result_reason})
        issues.append(ASSUMPTION)

        step = usage.step()
        trace = RunTrace(
            run_id=str(meta.get("run_id", "local")),
            strategy=Strategy(meta.get("strategy", Strategy.S.value)),
            model=cfg.models.experiment.name,
            prompt_version=cfg.prompt_version,
            temperature=cfg.models.experiment.temperature,
            parcel_id=state.parcel_id,
            started_at=datetime.fromisoformat(meta["started_at"])
            if "started_at" in meta
            else datetime.now(UTC),
            steps=[*state.steps, step],
        )
        report = Report(
            context=ctx, constraints=constraints, scenarios=scenarios, open_issues=issues, trace=trace
        )
        return {"report": report, "steps": [step]}

    return raport


def render_markdown(r: Report) -> str:
    ctx = r.context
    lines = [
        f"# Karta działki {ctx.parcel_id}",
        "",
        f"**Powierzchnia:** {ctx.parcel_area_m2:,.1f} m² · **Plan:** {ctx.plan_title or '–'}",
        (
            f"**Uchwała:** {ctx.resolution.numer if ctx.resolution else '–'} · "
            f"**Strategia:** {r.trace.strategy.value} · **Model:** {r.trace.model}"
        ),
        "",
        "## Tereny",
        "",
        "| Teren | Kategoria | Pow. w działce [m²] | Udział |",
        "|---|---|---|---|",
        *[f"| {z.symbol} | {z.kategoria or '–'} | {z.overlap_m2:,.1f} | {z.share:.0%} |" for z in ctx.zones],
        "",
        "## Parametry",
        "",
        "| Teren | Parametr | Wartość | Status | Źródło | Cytat |",
        "|---|---|---|---|---|---|",
    ]
    for c in sorted(r.constraints, key=lambda c: (c.applies_to, c.parameter.value)):
        value = (
            f"{c.value:g} {c.unit.value if c.unit else ''}" if c.value is not None else (c.value_text or "–")
        )
        quote = (c.quote or "").replace("\n", " ").replace("|", "/")
        lines.append(
            f"| {c.applies_to} | {c.parameter.value} | {value} | {c.status.value} | {c.section or '–'} | {quote[:120]} |"
        )
    lines += [
        "",
        "## PUM",
        "",
        "| Scenariusz | h_k [m] | k_PUM | PUM [m²] | Ogranicza |",
        "|---|---|---|---|---|",
    ]
    for s in r.scenarios:
        pum = f"{s.pum_m2:,.1f}" if s.pum_m2 is not None else f"brak: {s.no_result_reason}"
        binding = s.binding_constraint.value if s.binding_constraint else "–"
        lines.append(f"| {s.name.value} | {s.storey_height_m} | {s.pum_ratio} | {pum} | {binding} |")
    if r.open_issues:
        lines += ["", "## Do sprawdzenia", "", *[f"- {i}" for i in r.open_issues]]
    t = r.trace
    lines += [
        "",
        (
            f"<sub>run {t.run_id} · {t.llm_calls} wywołań LLM · {t.input_tokens}+{t.output_tokens} tokenów · "
            f"{t.duration_s:.1f} s</sub>"
        ),
        "",
        f"> {r.disclaimer}",
    ]
    return "\n".join(lines)
