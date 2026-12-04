"""Deterministic PUM calculator (documentation 3.5). The model never does arithmetic.

For each part of the parcel lying in a different residential zone, with area A:

    A_z = A * min(w_z, 1 - PBC_min)
    n   = min(floor(H_max / h_k), n_max)
    P_c = min(A * I_max, A_z * n)
    PUM = P_c * k_PUM

and the results are summed. A limit with status `missing` (the plan does not set it) is left out
and listed in `skipped`. A limit that is `conflicting`, or was never extracted, blocks the result:
the scenario returns `no_result_reason` instead of a number.

TODO(#14): reconcile with GeoScan `compute_site_yield` (geoscan-api/api/services/site_search/capacity.py).
"""

import math

from projekt_nlp.config import ScenarioAssumptions
from projekt_nlp.contract import Constraint, Parameter, PumScenario, ScenarioName, Status, ZoneShare

RESIDENTIAL = {"MW", "MU"}
_LIMITS = (
    Parameter.MAX_POW_ZABUDOWY,
    Parameter.MIN_PBC,
    Parameter.MAX_WYSOKOSC,
    Parameter.MAX_KONDYGNACJE,
    Parameter.INTENSYWNOSC_MAX,
)


class _Blocked(Exception):
    pass


def _limits(zone: str, constraints: list[Constraint]) -> tuple[dict[Parameter, float], set[Parameter]]:
    values: dict[Parameter, float] = {}
    skipped: set[Parameter] = set()
    for p in _LIMITS:
        found = [c for c in constraints if c.applies_to == zone and c.parameter is p]
        if not found:
            # Storey count is optional in most plans; the rest must be extracted (or marked missing).
            if p is Parameter.MAX_KONDYGNACJE:
                skipped.add(p)
                continue
            raise _Blocked(f"{zone}: brak parametru {p.value}")
        if any(c.status is Status.CONFLICTING for c in found):
            raise _Blocked(f"{zone}: sprzeczne wartości {p.value}")
        usable = [c for c in found if c.status in (Status.VERIFIED, Status.INFERRED) and c.value is not None]
        if usable:
            values[p] = min(c.value for c in usable)  # type: ignore[type-var]  # the strictest one
        else:
            skipped.add(p)
    return values, skipped


def _zone_pum(area: float, v: dict[Parameter, float], a: ScenarioAssumptions) -> tuple[float, Parameter]:
    cover = [x for x in (v.get(Parameter.MAX_POW_ZABUDOWY), _free(v)) if x is not None]
    a_z = area * min(cover) / 100 if cover else area

    storeys = []
    if Parameter.MAX_WYSOKOSC in v:
        storeys.append((math.floor(v[Parameter.MAX_WYSOKOSC] / a.storey_height_m), Parameter.MAX_WYSOKOSC))
    if Parameter.MAX_KONDYGNACJE in v:
        storeys.append((int(v[Parameter.MAX_KONDYGNACJE]), Parameter.MAX_KONDYGNACJE))

    options: list[tuple[float, Parameter]] = []
    if Parameter.INTENSYWNOSC_MAX in v:
        options.append((area * v[Parameter.INTENSYWNOSC_MAX], Parameter.INTENSYWNOSC_MAX))
    if storeys:
        n, by = min(storeys)
        options.append((a_z * n, by))
    if not options:
        raise _Blocked("brak ograniczenia wysokości i intensywności")
    p_c, binding = min(options)
    return p_c * a.pum_ratio, binding


def _free(v: dict[Parameter, float]) -> float | None:
    pbc = v.get(Parameter.MIN_PBC)
    return None if pbc is None else 100 - pbc


def compute_pum(
    zones: list[ZoneShare],
    constraints: list[Constraint],
    scenarios: dict[ScenarioName, ScenarioAssumptions],
) -> list[PumScenario]:
    residential = [z for z in zones if (z.kategoria or "") in RESIDENTIAL]
    results = []
    for name, a in scenarios.items():
        try:
            if not residential:
                raise _Blocked("działka nie leży na terenie MW ani MU")
            total, skipped, binding_area = 0.0, set(), {}
            for z in residential:
                values, sk = _limits(z.symbol, constraints)
                pum, binding = _zone_pum(z.overlap_m2, values, a)
                total += pum
                skipped |= sk
                binding_area[binding] = binding_area.get(binding, 0.0) + z.overlap_m2
            results.append(
                PumScenario(
                    name=name,
                    storey_height_m=a.storey_height_m,
                    pum_ratio=a.pum_ratio,
                    pum_m2=round(total, 1),
                    binding_constraint=max(binding_area, key=binding_area.__getitem__),
                    skipped=sorted(skipped),
                )
            )
        except _Blocked as e:
            results.append(
                PumScenario(
                    name=name,
                    storey_height_m=a.storey_height_m,
                    pum_ratio=a.pum_ratio,
                    no_result_reason=str(e),
                )
            )
    return results
