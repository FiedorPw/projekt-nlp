"""Agents and strategy graphs.

    shared/   agents used by S, P and SL (Źródeł, Ekstrakcji, Krytyk, Raportu): same nodes and
              prompts, so differences between strategies come from orchestration only
    b/        strategy B: one tool-calling agent with its own prompt
    s/ p/ sl/ strategy graphs wiring the shared agents
    example/  guided tour of LangGraph mechanisms on a hard-coded paragraph

Every strategy folder exposes `build_graph(cfg)`; projekt_nlp.run picks one by name.
"""
