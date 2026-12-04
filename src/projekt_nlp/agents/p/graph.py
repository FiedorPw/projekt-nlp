"""Strategy P (parallel, sectioning): after Źródeł, two extractors run at the same time, one on
general and one on detailed provisions. The Critic waits for both (fan-in), merges them and marks
disagreements as conflicting. Both write to `extracted`, whose reducer appends, so nothing is lost.
"""

from langgraph.graph import END, START, StateGraph

from projekt_nlp.agents.shared import Deps, make_ekstrakcja, make_krytyk, make_raport, make_zrodla
from projekt_nlp.config import Config
from projekt_nlp.contract import Scope
from projekt_nlp.state import RunState


def build_graph(cfg: Config):
    deps = Deps(cfg)
    g = StateGraph(RunState)
    g.add_node("zrodla", make_zrodla(deps))
    g.add_node("ekstrakcja_ogolne", make_ekstrakcja(deps, Scope.OGOLNE))
    g.add_node("ekstrakcja_szczegolowe", make_ekstrakcja(deps, Scope.SZCZEGOLOWE))
    g.add_node("krytyk", make_krytyk(deps))
    g.add_node("raport", make_raport(deps))
    g.add_edge(START, "zrodla")
    g.add_edge("zrodla", "ekstrakcja_ogolne")
    g.add_edge("zrodla", "ekstrakcja_szczegolowe")
    g.add_edge(["ekstrakcja_ogolne", "ekstrakcja_szczegolowe"], "krytyk")  # waits for both
    g.add_edge("krytyk", "raport")
    g.add_edge("raport", END)
    return g.compile()
