"""verify_quote(): stage 1 of the Critic, fully deterministic.

A constraint passes when (1) its quote occurs in the resolution text and (2) the quote contains
the numeric value. Matching ignores whitespace and line-break hyphenation (PDF text layer). An
exact match is tried first; otherwise a fuzzy match (difflib ratio >= `min_ratio`) is searched
for, inside the cited § when it can be found, else in the whole text. A fuzzy match must still
contain exactly the numbers of the quote.
"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from projekt_nlp.contract import Constraint, Status
from projekt_nlp.tools.paragraphs import Unit

_SECTION = re.compile(r"§\s*(\d+[a-z]?)")


@dataclass(frozen=True)
class QuoteCheck:
    ok: bool
    reason: str = ""
    ratio: float = 1.0


def normalize(text: str) -> str:
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)  # "zabudo-\nwy" -> "zabudowy"
    text = text.replace(" ", " ").replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


def number_forms(value: float) -> set[str]:
    """Ways a number is written in a resolution: 25, 25,0, 2,5, 2.5."""
    if value == int(value):
        n = int(value)
        return {str(n), f"{n},0", f"{n}.0"}
    s = f"{value:g}"
    return {s, s.replace(".", ",")}


_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _numbers(text: str) -> list[str]:
    return [n.replace(",", ".") for n in _NUMBER.findall(text)]


def _is_subsequence(needle: list[str], hay: list[str]) -> bool:
    it = iter(hay)
    return all(x in it for x in needle)


def _best_match(quote: str, haystack: str) -> tuple[float, str]:
    """Best fuzzy window for the quote. Returns (ratio, window)."""
    n = len(quote)
    if n == 0 or not haystack:
        return 0.0, ""
    step = max(1, n // 8)
    best, best_window = 0.0, ""
    for start in range(0, max(1, len(haystack) - n + 1), step):
        window = haystack[start : start + n + n // 10]
        m = SequenceMatcher(None, quote, window, autojunk=False)
        if m.quick_ratio() <= best:
            continue
        ratio = m.ratio()
        if ratio > best:
            best, best_window = ratio, window
            if best == 1.0:
                break
    return best, best_window


def verify_quote(c: Constraint, units: list[Unit], min_ratio: float) -> QuoteCheck:
    if c.status is Status.MISSING:
        return QuoteCheck(True)
    return verify_text(c.quote, c.section, c.value, units, min_ratio)


def verify_text(
    quote: str | None, section: str | None, value: float | None, units: list[Unit], min_ratio: float
) -> QuoteCheck:
    if not quote:
        return QuoteCheck(False, "brak cytatu", 0.0)

    q = normalize(quote)
    full = normalize("\n".join(u.text for u in units))
    ratio = 1.0
    if q not in full:
        m = _SECTION.search(section or "")
        cited = [u for u in units if m and u.paragraph == m.group(1)]
        scope = normalize("\n".join(u.text for u in cited)) if cited else full
        ratio, window = _best_match(q, scope)
        if ratio < min_ratio:
            return QuoteCheck(False, f"cytat nie występuje w uchwale (podobieństwo {ratio:.2f})", ratio)
        # Fuzzy matching tolerates OCR-like noise, never a different number ("25 m" vs "15 m").
        if not _is_subsequence(_numbers(q), _numbers(window)):
            return QuoteCheck(False, "liczby w cytacie różnią się od tekstu uchwały", ratio)

    if value is not None and not any(
        re.search(rf"(?<![\d,.]){re.escape(f)}(?!\d)", q) for f in number_forms(value)
    ):
        return QuoteCheck(False, f"cytat nie zawiera wartości {value:g}", ratio)
    return QuoteCheck(True, ratio=ratio)
