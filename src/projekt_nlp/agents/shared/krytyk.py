"""Krytyk: verifies extracted constraints, assigns statuses, merges parallel extractors.

Looks only at constraints added since its last pass (`reviewed_upto`), so in SL a correction
replaces the earlier answer for the same (parameter, zone) instead of piling up.

1. `verify_quote()` (code): the quote exists in the resolution and contains the value. Failures
   become `brak_cytatu` feedback and do not reach the report.
2. LLM review of what passed: verified / inferred / conflicting, plus feedback on missed
   exceptions, conflicts and units.

Several accepted answers with different values for one key (P: general vs detailed provisions)
are merged into one `conflicting` constraint.

Writes: `reviewed`, `feedback`, `iteration`, `reviewed_upto`, `steps`.
"""

import json
from typing import Literal

from pydantic import BaseModel, Field

from projekt_nlp.agents.shared.deps import Deps, format_units
from projekt_nlp.contract import AgentName, Constraint, Feedback, IssueType, Parameter, Scope, Status
from projekt_nlp.llm import Usage, load_prompt, structured
from projekt_nlp.state import RunState
from projekt_nlp.tools.verify import verify_quote

type Key = tuple[Parameter, str]


class Verdict(BaseModel):
    index: int
    status: Literal["verified", "inferred", "conflicting"]
    note: str | None = None


class Review(BaseModel):
    verdicts: list[Verdict]
    feedback: list[Feedback] = Field(default_factory=list)


def _key(c: Constraint) -> Key:
    return (c.parameter, c.applies_to)


def _merge(cs: list[Constraint]) -> Constraint:
    """One constraint per key. Detailed provisions first: they are written for this very zone.

    Only numeric parameters can conflict. Several text answers (purpose, roof, parking rules) are
    complementary provisions, so the first one is kept and the rest go into its note.
    """
    cs = sorted(cs, key=lambda c: c.scope is not Scope.SZCZEGOLOWE)
    numeric = [c for c in cs if c.value is not None]
    if numeric:
        # A text-only answer next to a number is usually the cross-reference that led to it
        # ("obowiązują przepisy § 12 ust. 5"), not a competing value.
        cs = numeric
        if len({(c.value, c.unit) for c in cs}) > 1 or any(c.status is Status.CONFLICTING for c in cs):
            values = "; ".join(f"{c.value:g} {c.unit.value if c.unit else ''} ({c.section})" for c in cs)
            return cs[0].model_copy(
                update={"status": Status.CONFLICTING, "note": f"rozbieżne wartości: {values}"}
            )
        return cs[0]
    if len(cs) == 1:
        return cs[0]
    extra = "; ".join(f"{c.value_text} ({c.section})" for c in cs[1:])
    note = "; ".join(x for x in (cs[0].note, f"także: {extra}") if x)
    return cs[0].model_copy(update={"note": note})


def make_krytyk(deps: Deps):
    system = load_prompt(deps.cfg, "krytyk")
    min_ratio = deps.cfg.thresholds.quote_match_min_ratio
    k = deps.cfg.limits.retrieval_top_k

    def krytyk(state: RunState) -> dict:
        usage = Usage(AgentName.KRYTYK, iteration=state.iteration)
        ctx = state.context
        new = state.extracted[state.reviewed_upto :]
        units = deps.units(ctx) if ctx else []
        feedback: list[Feedback] = []

        # Stage 1: deterministic quote check.
        passed: list[Constraint] = []
        for c in new:
            check = verify_quote(c, units, min_ratio)
            if check.ok:
                passed.append(c)
            else:
                feedback.append(
                    Feedback(
                        parameter=c.parameter,
                        applies_to=c.applies_to,
                        issue_type=IssueType.BRAK_CYTATU,
                        evidence=f"{c.section}: {check.reason}; cytat: {c.quote!r}"[:500],
                        target_agent=AgentName.EKSTRAKCJI,
                    )
                )

        # Stage 2: LLM review of everything that is not `missing`.
        to_review = [c for c in passed if c.status is not Status.MISSING]
        statuses: dict[int, Status] = {}
        if to_review and ctx is not None:
            index = deps.snap.index(deps.text_ids(ctx))
            cited = {c.section.split(" ust.")[0].replace("§", "").strip() for c in to_review if c.section}
            fragments = [u for u in units if u.paragraph in cited]
            for symbol in {c.applies_to for c in to_review}:
                fragments += index.for_zone(symbol, None, k)
            listing = [
                {"index": i}
                | c.model_dump(
                    mode="json",
                    include={
                        "parameter",
                        "applies_to",
                        "value",
                        "value_text",
                        "unit",
                        "scope",
                        "quote",
                        "section",
                        "note",
                    },
                )
                for i, c in enumerate(to_review)
            ]
            user = (
                "Ograniczenia do oceny:\n"
                + json.dumps(listing, ensure_ascii=False, indent=1)
                + f"\n\nFragmenty uchwały:\n\n{format_units(fragments)}"
            )
            review = structured(deps.model, Review, system, user, usage)
            statuses = {v.index: Status(v.status) for v in review.verdicts}
            feedback += [f.model_copy(update={"target_agent": AgentName.EKSTRAKCJI}) for f in review.feedback]

        accepted: dict[Key, list[Constraint]] = {}
        for i, c in enumerate(to_review):
            # Stage 1 passed and the model gave no verdict: the quote stands, so verified.
            status = statuses.get(i, Status.VERIFIED)
            accepted.setdefault(_key(c), []).append(c.model_copy(update={"status": status}))
        for c in passed:
            if c.status is Status.MISSING:
                accepted.setdefault(_key(c), []).append(c)

        reviewed = {_key(c): c for c in state.reviewed}
        for key, cs in accepted.items():
            found = [c for c in cs if c.status is not Status.MISSING]
            reviewed[key] = _merge(found) if found else cs[0]

        return {
            "reviewed": list(reviewed.values()),
            "feedback": feedback,
            "iteration": state.iteration + 1,
            "reviewed_upto": len(state.extracted),
            "steps": [usage.step()],
        }

    return krytyk
