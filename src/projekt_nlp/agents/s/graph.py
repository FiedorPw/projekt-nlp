"""Strategy S (sequential, prompt chaining): Źródeł -> Ekstrakcji -> Krytyk -> Raportu."""

from langgraph.graph import END, START, StateGraph

from projekt_nlp.agents.shared import Deps, make_ekstrakcja, make_krytyk, make_raport, make_zrodla
from projekt_nlp.config import Config
from projekt_nlp.state import RunState


def build_graph(cfg: Config):
    deps = Deps(cfg)
    g = StateGraph(RunState)
    g.add_node("zrodla", make_zrodla(deps))
    g.add_node("ekstrakcja", make_ekstrakcja(deps))
    g.add_node("krytyk", make_krytyk(deps))
    g.add_node("raport", make_raport(deps))
    g.add_edge(START, "zrodla")
    g.add_edge("zrodla", "ekstrakcja")
    g.add_edge("ekstrakcja", "krytyk")
    g.add_edge("krytyk", "raport")
    g.add_edge("raport", END)
    return g.compile()
