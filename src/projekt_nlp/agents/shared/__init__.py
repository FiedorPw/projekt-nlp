"""Multi-agent nodes used by strategy S (and by P / SL, if they are added back)."""

from projekt_nlp.agents.shared.deps import Deps
from projekt_nlp.agents.shared.ekstrakcja import make_ekstrakcja
from projekt_nlp.agents.shared.krytyk import make_krytyk
from projekt_nlp.agents.shared.raport import make_raport, render_markdown
from projekt_nlp.agents.shared.zrodla import make_zrodla

__all__ = ["Deps", "make_ekstrakcja", "make_krytyk", "make_raport", "make_zrodla", "render_markdown"]
