"""Shared data contract.

Every agent, the PUM calculator, the reference annotation (data/gold) and the evaluation
read and write these models. Agents never exchange free text: they exchange these objects.

Two rules are enforced here rather than left to prompts:
- "no data" (None) is never the same as zero, and a MISSING constraint carries no value;
- every non-missing constraint must point at its source (verbatim quote + section).
"""

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Parameter(StrEnum):
    """Planning parameters extracted per zone. Names follow the existing GeoScan extraction schema."""

    PRZEZNACZENIE = "przeznaczenie"
    MAX_WYSOKOSC = "max_wysokosc"
    MAX_KONDYGNACJE = "max_kondygnacje"
    INTENSYWNOSC_MIN = "intensywnosc_min"
    INTENSYWNOSC_MAX = "intensywnosc_max"
    MAX_POW_ZABUDOWY = "max_pow_zabudowy"
    MIN_PBC = "min_pbc"
    PARKING = "parking"
    DACH = "dach"
    LINIA_ZABUDOWY = "linia_zabudowy"


class Unit(StrEnum):
    M = "m"
    PROCENT = "%"
    WSKAZNIK = "wskaznik"  # dimensionless ratio, e.g. intensity 1.2
    KONDYGNACJE = "kondygnacje"
    MP_NA_MIESZKANIE = "mp/mieszkanie"
    MP_NA_100M2 = "mp/100m2"
    STOPNIE = "stopnie"


# Numeric parameters have exactly one allowed unit. Normalising here (e.g. building coverage
# always in %, never as 0.35) lets the evaluation compare values with zero tolerance.
NUMERIC_UNITS: dict[Parameter, Unit] = {
    Parameter.MAX_WYSOKOSC: Unit.M,
    Parameter.MAX_KONDYGNACJE: Unit.KONDYGNACJE,
    Parameter.INTENSYWNOSC_MIN: Unit.WSKAZNIK,
    Parameter.INTENSYWNOSC_MAX: Unit.WSKAZNIK,
    Parameter.MAX_POW_ZABUDOWY: Unit.PROCENT,
    Parameter.MIN_PBC: Unit.PROCENT,
}


class Status(StrEnum):
    """Verification status of a constraint."""

    # Fresh from an extractor, not yet reviewed. Never allowed in a final Report.
    UNVERIFIED = "unverified"
    # Quote confirmed in the resolution text, no objections from the Critic.
    VERIFIED = "verified"
    # Value follows from the text indirectly (general provisions, a cross-reference).
    INFERRED = "inferred"
    # The plan does not define this parameter.
    MISSING = "missing"
    # Sources or extractors disagree on the value.
    CONFLICTING = "conflicting"


class Scope(StrEnum):
    OGOLNE = "ogolne"  # general provisions, valid for all zones of the plan
    SZCZEGOLOWE = "szczegolowe"  # provisions written for this particular zone


class AgentName(StrEnum):
    ZRODEL = "zrodel"
    EKSTRAKCJI = "ekstrakcji"
    KRYTYK = "krytyk"
    RAPORTU = "raportu"
    BASELINE = "baseline"  # the single agent of strategy B


class Strategy(StrEnum):
    B = "B"  # single agent
    S = "S"  # sequential
    P = "P"  # two extractors in parallel (general / detailed provisions)
    SL = "SL"  # sequential with a Critic feedback loop


class IssueType(StrEnum):
    BRAK_CYTATU = "brak_cytatu"
    POMINIETY_WYJATEK = "pominiety_wyjatek"
    KONFLIKT = "konflikt"
    JEDNOSTKA = "jednostka"


class ActType(StrEnum):
    """Kinds of acts in the official journal, as stored in the snapshot (`uchwaly.typ`)."""

    PLAN = "plan"
    ZMIANA = "zmiana"
    ROZSTRZYGNIECIE_CZESC = "rozstrzygniecie_czesc"
    ROZSTRZYGNIECIE_CALOSC = "rozstrzygniecie_calosc"
    WYROK = "wyrok"


class ScenarioName(StrEnum):
    OSTROZNY = "ostrozny"
    BAZOWY = "bazowy"
    OPTYMISTYCZNY = "optymistyczny"


class Model(BaseModel):
    """Base for all contract models: unknown fields are an error, not silently dropped."""

    model_config = ConfigDict(extra="forbid")


def _blank(text: str | None) -> bool:
    return text is None or not text.strip()


class Constraint(Model):
    """One planning parameter for one zone, with its source."""

    parameter: Parameter
    applies_to: str = Field(min_length=1, description="Zone label from the plan, e.g. 'B2.5 MW/U'")
    value: float | None = Field(default=None, ge=0, description="Numeric value; None means no number")
    value_text: str | None = Field(default=None, description="Textual value, e.g. roof or parking rule")
    unit: Unit | None = None
    scope: Scope | None = None
    quote: str | None = Field(default=None, description="Verbatim fragment of the resolution")
    section: str | None = Field(default=None, description="Paragraph reference, e.g. '§ 12 ust. 3 pkt 2'")
    page: int | None = Field(default=None, ge=1)
    status: Status = Status.UNVERIFIED
    extracted_by: AgentName
    note: str | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> Constraint:
        if self.status is Status.MISSING:
            # A missing parameter must not carry a guessed value or a source.
            filled = [
                name
                for name in ("value", "value_text", "unit", "quote", "section", "page")
                if getattr(self, name) is not None
            ]
            if filled:
                raise ValueError(f"status 'missing' must not set: {', '.join(filled)}")
            return self

        if self.value is None and _blank(self.value_text):
            raise ValueError("a non-missing constraint needs value or value_text")
        if _blank(self.quote) or _blank(self.section):
            raise ValueError("a non-missing constraint needs quote and section")
        if self.value is not None and self.unit is None:
            raise ValueError("a numeric value needs a unit")

        expected = NUMERIC_UNITS.get(self.parameter)
        if expected is not None:
            if self.value is None:
                raise ValueError(f"{self.parameter.value} is numeric: value is required")
            if self.unit is not expected:
                raise ValueError(f"{self.parameter.value} must be given in '{expected.value}'")
        return self


class Feedback(Model):
    """A structured remark from the Critic, addressed to one agent."""

    parameter: Parameter
    applies_to: str = Field(min_length=1)
    issue_type: IssueType
    evidence: str = Field(min_length=1, description="Why this is a problem, with a quote if possible")
    target_agent: AgentName


class ActRef(Model):
    """Reference to an act in the official journal (row of `uchwaly` in the snapshot)."""

    uchwala_id: int
    typ: ActType
    numer: str | None = None
    tytul: str | None = None
    data_aktu: date | None = None
    wynik: str | None = Field(default=None, description="Outcome of a ruling, e.g. 'niewaznosc_czesc'")
    pdf_url: str | None = None
    text_path: str | None = None


class ZoneShare(Model):
    """A planning zone under the parcel and the part of the parcel it covers."""

    teren_id: int
    symbol: str = Field(min_length=1, description="Zone label, e.g. 'B2.5 MW/U'")
    kategoria: str | None = None
    overlap_m2: float = Field(gt=0)
    share: float = Field(gt=0, le=1, description="overlap_m2 / parcel area")


class PlanContext(Model):
    """Output of the Sources agent: which plan and resolution apply and what lies under the parcel."""

    parcel_id: str = Field(min_length=1)
    parcel_area_m2: float = Field(gt=0)
    plan_gml_id: str | None = None
    plan_title: str | None = None
    resolution: ActRef | None = Field(default=None, description="The resolution currently in force")
    related_acts: list[ActRef] = Field(
        default_factory=list, description="Amendments, supervisory decisions and court rulings"
    )
    zones: list[ZoneShare] = Field(default_factory=list)
    invalid_provisions: list[str] = Field(
        default_factory=list,
        description="Provisions no longer in force (supervisory decision, ruling), e.g. '§ 18 ust. 4 pkt 5'",
    )
    gaps: list[str] = Field(default_factory=list, description="Data the agent could not establish")

    @model_validator(mode="after")
    def _check_consistency(self) -> PlanContext:
        # 1 % slack: zone polygons do not tile the parcel perfectly.
        if sum(z.share for z in self.zones) > 1.01:
            raise ValueError("zone shares add up to more than the parcel area")
        # The agent must report missing data explicitly instead of returning an empty result.
        if (self.resolution is None or not self.zones) and not self.gaps:
            raise ValueError("no resolution or no zones: 'gaps' must explain what is missing")
        return self


class StepTrace(Model):
    """Cost of one agent step."""

    agent: AgentName
    iteration: int = Field(default=0, ge=0, description="Critic loop iteration, 0 for the first pass")
    llm_calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    duration_s: float = Field(default=0.0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)


class RunTrace(Model):
    """Everything needed to reproduce a run and to count its cost."""

    run_id: str = Field(min_length=1)
    strategy: Strategy
    model: str
    prompt_version: str
    temperature: float | None = Field(description="None = provider default")
    parcel_id: str
    started_at: datetime
    steps: list[StepTrace] = Field(default_factory=list)

    # Plain properties, not computed fields: computed fields are serialised and would then be
    # rejected as unknown keys when the JSON is loaded back (extra="forbid").
    @property
    def llm_calls(self) -> int:
        return sum(s.llm_calls for s in self.steps)

    @property
    def input_tokens(self) -> int:
        return sum(s.input_tokens for s in self.steps)

    @property
    def output_tokens(self) -> int:
        return sum(s.output_tokens for s in self.steps)

    @property
    def duration_s(self) -> float:
        return sum(s.duration_s for s in self.steps)

    @property
    def cost_usd(self) -> float:
        return sum(s.cost_usd for s in self.steps)


class PumScenario(Model):
    """Result of the deterministic PUM calculator for one set of assumptions."""

    name: ScenarioName
    storey_height_m: float = Field(gt=0)
    pum_ratio: float = Field(gt=0, le=1)
    pum_m2: float | None = Field(default=None, ge=0)
    binding_constraint: Parameter | None = Field(
        default=None, description="The limit that capped the result first"
    )
    skipped: list[Parameter] = Field(
        default_factory=list, description="Limits the plan does not define, left out of the calculation"
    )
    no_result_reason: str | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> PumScenario:
        # Either a number or an explanation why there is none, never both and never neither.
        has_number = self.pum_m2 is not None
        has_reason = not _blank(self.no_result_reason)
        if has_number == has_reason:
            raise ValueError("set exactly one of pum_m2 and no_result_reason")
        return self


DISCLAIMER = (
    "Wynik jest wstępnym screeningiem działki na podstawie tekstu uchwały. "
    "Nie jest projektem architektonicznym ani opinią prawną."
)


class Report(Model):
    """Final output of every strategy: the parcel card."""

    context: PlanContext
    constraints: list[Constraint]
    scenarios: list[PumScenario]
    open_issues: list[str] = Field(default_factory=list, description="Items a human has to check")
    disclaimer: str = DISCLAIMER
    trace: RunTrace

    @model_validator(mode="after")
    def _check_consistency(self) -> Report:
        unreviewed = [c for c in self.constraints if c.status is Status.UNVERIFIED]
        if unreviewed:
            raise ValueError(f"{len(unreviewed)} constraint(s) reached the report without review")
        names = [s.name for s in self.scenarios]
        if len(names) != len(set(names)):
            raise ValueError("duplicate PUM scenario")
        return self

    @property
    def missing(self) -> list[Constraint]:
        return [c for c in self.constraints if c.status is Status.MISSING]

    @property
    def conflicting(self) -> list[Constraint]:
        return [c for c in self.constraints if c.status is Status.CONFLICTING]
