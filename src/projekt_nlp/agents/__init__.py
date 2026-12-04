"""Agent nodes. Each one is a LangGraph node: reads RunState, returns only the fields it owns."""

from projekt_nlp.agents.baseline import baseline
from projekt_nlp.agents.ekstrakcja import ekstrakcja
from projekt_nlp.agents.krytyk import krytyk
from projekt_nlp.agents.raport import raport
from projekt_nlp.agents.zrodla import zrodla

__all__ = ["baseline", "ekstrakcja", "krytyk", "raport", "zrodla"]
