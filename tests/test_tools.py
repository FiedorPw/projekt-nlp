"""Deterministic tools: paragraph parser, quote check, retrieval, PUM calculator, Critic merge.
No API calls, no snapshot needed."""

import pytest

from projekt_nlp.agents.shared.krytyk import _merge
from projekt_nlp.config import load_config
from projekt_nlp.contract import (
    AgentName,
    Constraint,
    Parameter,
    ScenarioName,
    Scope,
    Status,
    Unit,
    ZoneShare,
)
from projekt_nlp.tools.calculator import compute_pum
from projekt_nlp.tools.paragraphs import parse
from projekt_nlp.tools.retrieval import Index
from projekt_nlp.tools.verify import verify_text

TEXT = """\
UCHWAŁA NR LVII/1796/2021
§ 1. 1. Uchwala się miejscowy plan.
2. Plan obejmuje obszar w granicach.
§ 2. Ilekroć w uchwale jest mowa o wysokości, należy przez to rozumieć zgodnie z § 18 ust. 4.
§ 12 ust. 5 nie zaczyna nowego paragrafu.
Dziennik Urzędowy Województwa Mazowieckiego
– 7 –
Poz. 12107
§ 3. Dla terenu oznaczonego symbolem A.3.MW ustala się:
1. Przeznaczenie: zabudowa mieszkaniowa wielorodzinna.
2. Parametry:
1) maksymalna intensywność zabudowy dla działki: 1,5;
2) maksymalna powierzchnia zabu-
dowy: 30% powierzchni działki;
3) maksymalna wysokość zabudowy: 15 m.
§ 4. Uchwała wchodzi w życie po 30 dniach.
Przewodnicząca Rady m.st. Warszawy
§ 5. To jest załącznik, nie paragraf.
"""
UNITS = parse(TEXT, 1)


def test_parse_sections_pages_and_zones():
    assert [u.section for u in UNITS] == [
        "§ 1 ust. 1",
        "§ 1 ust. 2",
        "§ 2",
        "§ 3 ust. 1",
        "§ 3 ust. 2",
        "§ 4",
    ]
    s3 = [u for u in UNITS if u.paragraph == "3"]
    assert all(u.page == 7 and u.zones == ("A.3.MW",) for u in s3)
    assert "Dziennik" not in "\n".join(u.text for u in UNITS)  # page header stripped
    assert "§ 12 ust. 5" in UNITS[2].text  # a wrapped reference stays inside § 2


@pytest.mark.parametrize(
    ("quote", "section", "value", "ok"),
    [
        ("maksymalna intensywność zabudowy dla działki: 1,5;", "§ 3 ust. 2 pkt 1", 1.5, True),
        ("maksymalna powierzchnia zabudowy: 30% powierzchni działki", "§ 3", 30, True),  # hyphenated line
        ("maksymalna   wysokość\nzabudowy: 15 m", "§ 3", 15, True),  # whitespace
        ("maksymalna wysokość zabudowy: 15 m", "§ 3", 18, False),  # value not in quote
        ("maksymalna wysokość zabudowy: 25 m", "§ 3", 25, False),  # quote not in text
        (None, "§ 3", 15, False),
    ],
)
def test_verify_text(quote, section, value, ok):
    assert verify_text(quote, section, value, UNITS, 0.95).ok is ok


def test_retrieval_picks_the_zone_paragraph():
    index = Index(UNITS)
    detailed = index.for_zone("A.3.MW", Scope.SZCZEGOLOWE, 5)
    assert {u.paragraph for u in detailed} == {"3"}
    general = index.for_zone("A.3.MW", Scope.OGOLNE, 5)
    assert all(not u.zones for u in general)


def c(parameter: Parameter, value=None, unit=None, status=Status.VERIFIED, **kw) -> Constraint:
    return Constraint(
        parameter=parameter,
        applies_to="A.3.MW",
        value=value,
        unit=unit,
        status=status,
        quote=None if status is Status.MISSING else "cytat",
        section=None if status is Status.MISSING else "§ 3",
        extracted_by=AgentName.EKSTRAKCJI,
        **kw,
    )


A3 = [
    c(Parameter.INTENSYWNOSC_MAX, 1.5, Unit.WSKAZNIK),
    c(Parameter.MAX_POW_ZABUDOWY, 30, Unit.PROCENT),
    c(Parameter.MIN_PBC, 40, Unit.PROCENT),
    c(Parameter.MAX_WYSOKOSC, 15, Unit.M),
    c(Parameter.MAX_KONDYGNACJE, 5, Unit.KONDYGNACJE),
]
ZONE = ZoneShare(teren_id=1, symbol="A.3.MW", kategoria="MW", overlap_m2=2467.8, share=1.0)


def test_calculator_matches_hand_computation():
    # A_z = 2467.8 * min(30%, 60%) = 740.34; bazowy: n = min(15 // 3.0, 5) = 5
    # P_c = min(2467.8 * 1.5, 740.34 * 5) = 3701.7; PUM = 3701.7 * 0.75 = 2776.3
    s = {x.name: x for x in compute_pum([ZONE], A3, load_config().scenarios)}
    assert s[ScenarioName.BAZOWY].pum_m2 == pytest.approx(2776.3, abs=0.1)
    assert s[ScenarioName.OSTROZNY].pum_m2 == pytest.approx(740.34 * 4 * 0.70, abs=0.1)
    assert s[ScenarioName.OSTROZNY].binding_constraint is Parameter.MAX_WYSOKOSC


def test_calculator_skips_missing_and_blocks_conflicting():
    scen = load_config().scenarios
    no_storeys = [x for x in A3 if x.parameter is not Parameter.MAX_KONDYGNACJE]
    assert all(s.pum_m2 for s in compute_pum([ZONE], no_storeys, scen))  # optional limit

    missing = [*no_storeys[:-1], c(Parameter.MAX_WYSOKOSC, status=Status.MISSING)]
    result = compute_pum([ZONE], missing, scen)
    assert all(Parameter.MAX_WYSOKOSC in s.skipped for s in result)

    conflicting = [*no_storeys[:-1], c(Parameter.MAX_WYSOKOSC, 15, Unit.M, status=Status.CONFLICTING)]
    assert all(
        s.pum_m2 is None and "sprzeczne" in s.no_result_reason for s in compute_pum([ZONE], conflicting, scen)
    )

    roads = ZONE.model_copy(update={"kategoria": "KD"})
    assert all(s.pum_m2 is None for s in compute_pum([roads], A3, scen))


def test_merge_numeric_conflict_and_text_complement():
    detailed = c(Parameter.MAX_WYSOKOSC, 15, Unit.M, scope=Scope.SZCZEGOLOWE)
    general = c(Parameter.MAX_WYSOKOSC, 12, Unit.M, scope=Scope.OGOLNE)
    assert _merge([general, detailed]).status is Status.CONFLICTING
    assert _merge([detailed, detailed.model_copy()]).status is Status.VERIFIED

    ref = c(Parameter.PARKING, value_text="obowiązują przepisy § 12 ust. 5")
    number = c(Parameter.PARKING, 1, Unit.MP_NA_MIESZKANIE)
    assert _merge([ref, number]).value == 1  # a cross-reference is not a competing value

    a, b = c(Parameter.DACH, value_text="płaski"), c(Parameter.DACH, value_text="kąt 0–12°")
    merged = _merge([a, b])
    assert merged.status is Status.VERIFIED and "kąt 0–12°" in merged.note


def test_all_strategy_graphs_compile():
    from projekt_nlp.run import GRAPHS

    cfg = load_config()
    if not cfg.paths.snapshot_db.exists():
        pytest.skip("snapshot not in data/")
    nodes = {s: set(build(cfg).get_graph().nodes) for s, build in GRAPHS.items()}
    assert {"baseline", "raport"} <= nodes[next(iter(nodes))]
    assert all("raport" in n for n in nodes.values())
