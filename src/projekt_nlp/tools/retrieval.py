"""BM25 over resolution units. Deterministic, no API cost.

Polish is heavily inflected ("wysokość", "wysokości"), so words are cut to a 6-letter prefix, a
crude but effective stand-in for stemming. Zone symbols ("A.3.MW") are kept whole.
"""

import re

from rank_bm25 import BM25Okapi

from projekt_nlp.contract import Parameter, Scope
from projekt_nlp.tools.paragraphs import Unit

_SYMBOL = re.compile(r"\b[\dA-Z][\w.\-/]*\.[A-Z][\w\-/]*\b")
_WORD = re.compile(r"\w+")
STEM = 6

KEYWORDS: dict[Parameter, str] = {
    Parameter.PRZEZNACZENIE: "przeznaczenie podstawowe dopuszczalne",
    Parameter.MAX_WYSOKOSC: "maksymalna wysokość zabudowy budynków m",
    Parameter.MAX_KONDYGNACJE: "maksymalna liczba kondygnacji nadziemnych",
    Parameter.INTENSYWNOSC_MIN: "minimalna intensywność zabudowy",
    Parameter.INTENSYWNOSC_MAX: "maksymalna intensywność zabudowy",
    Parameter.MAX_POW_ZABUDOWY: "maksymalna powierzchnia zabudowy działki",
    Parameter.MIN_PBC: "minimalny udział powierzchni biologicznie czynnej",
    Parameter.PARKING: "miejsca postojowe parkingowe samochodów rowerów wskaźnik",
    Parameter.DACH: "dach dachy kąt nachylenia połaci geometria",
    Parameter.LINIA_ZABUDOWY: "linie zabudowy nieprzekraczalne obowiązujące",
}


def tokenize(text: str) -> list[str]:
    symbols = [s.lower() for s in _SYMBOL.findall(text)]
    words = [w.lower()[:STEM] for w in _WORD.findall(text) if len(w) > 1]
    return symbols + words


class Index:
    def __init__(self, units: list[Unit]):
        self.units = units
        # The § header (with the zone symbol) is indexed with every ustęp of that §.
        self._bm25 = BM25Okapi([tokenize(u.header + "\n" + u.text) for u in units] or [[""]])
        self._general: Index | None = None

    def search(self, query: str, k: int) -> list[Unit]:
        if not self.units:
            return []
        scores = self._bm25.get_scores(tokenize(query))
        ranked = sorted(range(len(self.units)), key=lambda i: scores[i], reverse=True)
        return [self.units[i] for i in ranked[:k] if scores[i] > 0]

    def for_zone(self, symbol: str, scope: Scope | None, k: int) -> list[Unit]:
        """Units an extractor should read for one zone.

        Detailed provisions: every ustęp of the § dedicated to the zone, taken whole (it is short
        and it is where most parameters are). General provisions: top-k BM25 hits among
        paragraphs not dedicated to any zone, for all parameter keywords plus the symbol.
        """
        detailed: list[Unit] = []
        if scope in (None, Scope.SZCZEGOLOWE):
            detailed = [u for u in self.units if symbol in u.zones]

        general: list[Unit] = []
        if scope in (None, Scope.OGOLNE):
            if self._general is None:
                self._general = Index([u for u in self.units if not u.zones])
            for p in Parameter:
                for u in self._general.search(f"{symbol} {KEYWORDS[p]}", 2):
                    if u not in general:
                        general.append(u)
        return detailed + general[:k]
