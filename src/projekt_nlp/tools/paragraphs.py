"""Split resolution text into units (§ or § + ust.) with section label and page number.

The snapshot text is the PDF text layer with pages glued together. Each page after the first
starts with the journal header ("Dziennik Urzędowy...", "– N –", "Poz. NNN"); those lines give the
page number and are removed from unit text so quotes do not span them.
"""

import re
from dataclasses import dataclass

_PARAGRAPH = re.compile(r"^§\s*(\d+[a-z]?)\.\s*(.*)$")
_UST = re.compile(r"^(\d+[a-z]?)\.\s+(.*)$")
_PAGE = re.compile(r"^[–-]\s*(\d+)\s*[–-]$")
_HEADER = re.compile(r"^(Dziennik Urzędowy Województwa|Poz\.\s*\d+$)")
_APPENDIX = re.compile(r"^(Załącznik\s+(nr|Nr)\b|UZASADNIENIE\b|Uzasadnienie\b|Przewodnicząc[ya])")
_ZONE_HEADER = re.compile(r"symbol(?:em|ami)\s+([^:]+?)\s+ustala się", re.IGNORECASE)


@dataclass(frozen=True)
class Unit:
    uchwala_id: int
    paragraph: str  # "18"
    ust: str | None  # "4", or None for a § without numbered ustępy
    page: int
    header: str  # first line of the §, e.g. "§ 18. Dla terenu oznaczonego symbolem A.3.MW ustala się:"
    text: str  # unit text, lines joined with "\n"

    @property
    def section(self) -> str:
        return f"§ {self.paragraph}" + (f" ust. {self.ust}" if self.ust else "")

    @property
    def zones(self) -> tuple[str, ...]:
        """Zone symbols this § is dedicated to (detailed provisions); empty for general provisions."""
        m = _ZONE_HEADER.search(self.header)
        if not m:
            return ()
        return tuple(s.strip() for s in re.split(r",|\boraz\b|\bi\b", m.group(1)) if s.strip())


def _num(label: str) -> int:
    return int(re.match(r"\d+", label).group())  # type: ignore[union-attr]


def parse(text: str, uchwala_id: int = 0) -> list[Unit]:
    """Paragraphs are accepted only in sequence (§ 1, § 2, ...), which skips § references that
    happen to start a wrapped line and anything in the appendices after the last §."""
    paragraphs: list[tuple[str, int, list[tuple[int, str]]]] = []  # (label, page, [(page, line)])
    page = 1
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if m := _PAGE.match(line):
            page = int(m.group(1))
            continue
        if _HEADER.match(line):
            continue
        if paragraphs and _APPENDIX.match(line):
            break
        m = _PARAGRAPH.match(line)
        if m and _num(m.group(1)) == (_num(paragraphs[-1][0]) + 1 if paragraphs else 1):
            paragraphs.append((m.group(1), page, [(page, line)]))
        elif paragraphs:
            paragraphs[-1][2].append((page, line))

    units: list[Unit] = []
    for label, start_page, lines in paragraphs:
        header = lines[0][1]
        # Ustępy: "1. ..." lines numbered 1, 2, 3... ; the first may sit on the § line itself.
        rest_of_header = _PARAGRAPH.match(header).group(2)  # type: ignore[union-attr]
        chunks: list[tuple[str | None, int, list[str]]] = []
        first = _UST.match(rest_of_header)
        if first and first.group(1) == "1":
            chunks.append(("1", start_page, [header]))
        else:
            chunks.append((None, start_page, [header]))
        for pg, line in lines[1:]:
            m = _UST.match(line)
            expected = 1 if chunks[-1][0] is None else _num(chunks[-1][0]) + 1
            if m and _num(m.group(1)) == expected:
                chunks.append((m.group(1), pg, [line]))
            else:
                chunks[-1][2].append(line)
        if len(chunks) > 1 and chunks[0][0] is None and len(chunks[0][2]) == 1:
            # Header line alone before "1." is not a unit; it is kept as `header` of every ustęp.
            chunks = chunks[1:]
        for ust, pg, body in chunks:
            units.append(Unit(uchwala_id, label, ust, pg, header, "\n".join(body)))
    return units
