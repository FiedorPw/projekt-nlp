"""Read-only access to the frozen GeoScan snapshot (data/mpzp_warszawa.sqlite).

Schema and keys: see the snapshot README (GeoScan/mpzp-snapshot-warszawa/README.md). Everything
here is plain SQL; interpretation (which provisions an act invalidated) is left to the agent.
"""

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from functools import cache
from pathlib import Path

from projekt_nlp.contract import ActRef, ActType, ZoneShare
from projekt_nlp.tools.paragraphs import Unit, parse
from projekt_nlp.tools.retrieval import Index

MIN_ZGODNOSC = 0.8  # documentation 1.5: at least 80% of zone symbols must occur in the text


@dataclass
class ParcelData:
    parcel_id: str
    area_m2: float
    zones: list[ZoneShare]
    plan_gml_id: str | None = None
    plan_title: str | None = None
    resolution: ActRef | None = None
    related_acts: list[ActRef] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)


def _act(row: sqlite3.Row) -> ActRef:
    return ActRef(
        uchwala_id=row["uchwala_id"],
        typ=ActType(row["typ"]),
        numer=row["numer"],
        tytul=row["tytul"],
        data_aktu=date.fromisoformat(row["data_aktu"]) if row["data_aktu"] else None,
        wynik=row["wynik"],
        pdf_url=row["pdf_url"],
    )


class Snapshot:
    def __init__(self, path: Path):
        if not path.exists():
            raise FileNotFoundError(f"snapshot not found: {path} (copy mpzp_warszawa.sqlite into data/)")
        self.con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.con.row_factory = sqlite3.Row

    def parcel(self, parcel_id: str, zone_share_min: float = 0.0) -> ParcelData:
        row = self.con.execute("SELECT pole_m2 FROM dzialki WHERE id_dzialki = ?", (parcel_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown parcel {parcel_id}")
        data = ParcelData(parcel_id, row["pole_m2"], [])

        rows = self.con.execute(
            """
            SELECT u.teren_id, u.pole_przeciecia_m2, u.udzial, t.oznaczenie, t.kategoria,
                   p.plan_gml_id, p.tytul_planu, s.uchwala_id, s.zgodnosc
            FROM udzialy u
            JOIN tereny t USING (teren_id)
            LEFT JOIN plany p ON p.numer_uchwaly = t.numer_uchwaly_planu
            LEFT JOIN plany_spis s USING (plan_gml_id)
            WHERE u.id_dzialki = ? AND u.udzial >= ?
            ORDER BY u.udzial DESC
            """,
            (parcel_id, zone_share_min),
        ).fetchall()
        if not rows:
            data.gaps.append("brak terenów planistycznych pod działką (brak wiersza w udzialy)")
            return data

        # One plan per report: the plan of the zone covering most of the parcel.
        main = rows[0]
        data.plan_gml_id, data.plan_title = main["plan_gml_id"], main["tytul_planu"]
        for r in rows:
            if r["plan_gml_id"] != main["plan_gml_id"]:
                data.gaps.append(
                    f"teren {r['oznaczenie']} należy do innego planu ({r['plan_gml_id']}), pominięty"
                )
                continue
            data.zones.append(
                ZoneShare(
                    teren_id=r["teren_id"],
                    symbol=r["oznaczenie"],
                    kategoria=r["kategoria"],
                    overlap_m2=r["pole_przeciecia_m2"],
                    share=min(1.0, r["udzial"]),
                )
            )

        if main["plan_gml_id"] is None:
            data.gaps.append("numer uchwały terenu nie ma odpowiednika w tabeli plany")
            return data
        if main["uchwala_id"] is None:
            data.gaps.append("plan nie ma dopasowanej uchwały w dzienniku urzędowym, brak tekstu")
            return data
        if main["zgodnosc"] is not None and main["zgodnosc"] < MIN_ZGODNOSC:
            data.gaps.append(f"niska zgodność oznaczeń terenów z tekstem uchwały ({main['zgodnosc']:.2f})")

        act = self.con.execute("SELECT * FROM uchwaly WHERE uchwala_id = ?", (main["uchwala_id"],)).fetchone()
        data.resolution = _act(act)
        if act["klasa_tekstu"] != "tekst":
            data.gaps.append("uchwała główna jest skanem, tekst szczątkowy")

        related = self.con.execute(
            """
            SELECT DISTINCT u.* FROM uchwaly u
            WHERE u.uchwala_id != :main AND (
                u.uchwala_id IN (SELECT uchwala_id FROM uchwaly_plany WHERE plan_gml_id = :plan)
                OR u.uchwala_id IN (SELECT uchwala_id FROM uchwaly_dotyczy WHERE dotyczy_uchwala_id = :main))
            ORDER BY u.data_aktu
            """,
            {"main": main["uchwala_id"], "plan": main["plan_gml_id"]},
        ).fetchall()
        data.related_acts = [_act(r) for r in related]
        return data

    def text(self, uchwala_id: int) -> str:
        row = self.con.execute(
            "SELECT tekst FROM uchwaly_tekst WHERE uchwala_id = ?", (uchwala_id,)
        ).fetchone()
        return (row["tekst"] or "") if row else ""

    def units(self, uchwala_id: int) -> list[Unit]:
        return _units(self, uchwala_id)

    def index(self, uchwala_ids: tuple[int, ...]) -> Index:
        return _index(self, uchwala_ids)


@cache
def _units(snap: Snapshot, uchwala_id: int) -> list[Unit]:
    return parse(snap.text(uchwala_id), uchwala_id)


@cache
def _index(snap: Snapshot, uchwala_ids: tuple[int, ...]) -> Index:
    return Index([u for i in uchwala_ids for u in _units(snap, i)])


@cache
def open_snapshot(path: Path) -> Snapshot:
    return Snapshot(path)
