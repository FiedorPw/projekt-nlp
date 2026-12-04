"""Strategy SL (sequential with a loop, evaluator-optimizer): like S, but the Critic may send
feedback back to the extractor, at most `limits.max_critic_iterations` times."""

from langgraph.graph import END, START, StateGraph

from projekt_nlp.agents.shared import Deps, make_ekstrakcja, make_krytyk, make_raport, make_zrodla
from projekt_nlp.config import Config
from projekt_nlp.contract import AgentName
from projekt_nlp.state import RunState


def build_graph(cfg: Config):
    deps = Deps(cfg)
    max_iter = cfg.limits.max_critic_iterations

    def route(state: RunState) -> str:
        # `iteration` = Critic passes so far; the first pass is not a loop iteration.
        wants_fix = any(f.target_agent is AgentName.EKSTRAKCJI for f in state.feedback)
        return "ekstrakcja" if wants_fix and state.iteration <= max_iter else "raport"

    g = StateGraph(RunState)
    g.add_node("zrodla", make_zrodla(deps))
    g.add_node("ekstrakcja", make_ekstrakcja(deps))
    g.add_node("krytyk", make_krytyk(deps))
    g.add_node("raport", make_raport(deps))
    g.add_edge(START, "zrodla")
    g.add_edge("zrodla", "ekstrakcja")
    g.add_edge("ekstrakcja", "krytyk")
    g.add_conditional_edges("krytyk", route, ["ekstrakcja", "raport"])
    g.add_edge("raport", END)
    return g.compile()
