"""Agents and strategy graphs.

    shared/   multi-agent nodes (Źródeł, Ekstrakcji, Krytyk, Raportu), wired by strategy S
    b/        strategy B: one tool-calling agent with its own prompt
    s/        strategy S: sequential graph on the shared agents
    example/  guided tour of LangGraph mechanisms on a hard-coded paragraph

Every strategy folder exposes `build_graph(cfg)`; projekt_nlp.run picks one by name.
"""
