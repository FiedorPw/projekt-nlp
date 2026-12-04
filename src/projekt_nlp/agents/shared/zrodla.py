"""Agent Źródeł: which plan applies to the parcel, what lies under it, what is no longer in force.

The lookup is plain SQL (tools/snapshot.py). The model is called only when the plan has
amendments, supervisory decisions or rulings: it reads them and lists the provisions they
invalidated or changed. A plan without such acts costs no tokens here.

Writes: `context`, `steps`.
"""

from pydantic import BaseModel, Field

from projekt_nlp.agents.shared.deps import Deps
from projekt_nlp.contract import ActType, AgentName, PlanContext
from projekt_nlp.llm import Usage, load_prompt, structured
from projekt_nlp.state import RunState

ACT_TEXT_CHARS = 6000


class SourcesReview(BaseModel):
    invalid_provisions: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


def make_zrodla(deps: Deps):
    system = load_prompt(deps.cfg, "zrodla")

    def zrodla(state: RunState) -> dict:
        usage = Usage(AgentName.ZRODEL)
        d = deps.snap.parcel(state.parcel_id, deps.cfg.thresholds.zone_share_min)
        invalid: list[str] = []
        gaps = list(d.gaps)

        acts = [a for a in d.related_acts if a.typ is not ActType.PLAN]
        if acts and d.resolution and d.zones:
            blocks = []
            for a in acts:
                text = deps.snap.text(a.uchwala_id)[:ACT_TEXT_CHARS]
                blocks.append(
                    f"## {a.typ.value} {a.numer or ''} z {a.data_aktu}, wynik: {a.wynik}\n{a.tytul}\n\n{text}"
                )
            user = (
                f"Uchwała główna: {d.resolution.numer} ({d.resolution.tytul})\n"
                f"Tereny pod działką: {', '.join(z.symbol for z in d.zones)}\n\n"
                "Akty powiązane:\n\n" + "\n\n".join(blocks)
            )
            review = structured(deps.model, SourcesReview, system, user, usage)
            invalid, gaps = review.invalid_provisions, gaps + review.gaps

        context = PlanContext(
            parcel_id=state.parcel_id,
            parcel_area_m2=d.area_m2,
            plan_gml_id=d.plan_gml_id,
            plan_title=d.plan_title,
            resolution=d.resolution,
            related_acts=d.related_acts,
            zones=d.zones,
            invalid_provisions=invalid,
            gaps=gaps,
        )
        return {"context": context, "steps": [usage.step()]}

    return zrodla
