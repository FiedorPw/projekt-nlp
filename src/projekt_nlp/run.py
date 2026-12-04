"""Run one strategy on one parcel and save the result.

    uv run mas S 146502_8.1111.16          # strategy S
    uv run mas P 146502_8.1111.16 --rep 2  # third repetition of P

Writes runs/<run_id>.json (Report) and runs/<run_id>.md (parcel card), and appends the RunTrace
to runs/traces.jsonl: the offline source of truth for metrics and cost (LangSmith keeps 14 days).
"""

import argparse
from collections.abc import Callable
from pathlib import Path

from langgraph.graph.state import CompiledStateGraph

from projekt_nlp.agents import b, p, s, sl
from projekt_nlp.agents.shared import render_markdown
from projekt_nlp.config import Config, load_config
from projekt_nlp.contract import Report, Strategy
from projekt_nlp.state import RunState
from projekt_nlp.tracing import check_env, flush, run_config

GRAPHS: dict[Strategy, Callable[[Config], CompiledStateGraph]] = {
    Strategy.B: b.build_graph,
    Strategy.S: s.build_graph,
    Strategy.P: p.build_graph,
    Strategy.SL: sl.build_graph,
}


def run(strategy: Strategy, parcel_id: str, rep: int = 0, cfg: Config | None = None) -> Report:
    cfg = cfg or load_config()
    check_env()
    graph = GRAPHS[strategy](cfg)
    config = run_config(strategy, parcel_id, cfg, rep=rep)
    try:
        out = graph.invoke({"parcel_id": parcel_id}, config)
    finally:
        flush()
    report = RunState.model_validate(out).report
    assert report is not None, "graph ended without a report"
    save(report, cfg.paths.runs_dir)
    return report


def save(report: Report, runs_dir: Path) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    stem = runs_dir / report.trace.run_id
    stem.with_suffix(".json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    stem.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")
    with open(runs_dir / "traces.jsonl", "a", encoding="utf-8") as f:
        f.write(report.trace.model_dump_json() + "\n")
    return stem.with_suffix(".md")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("strategy", type=Strategy, choices=list(Strategy))
    ap.add_argument("parcel_id")
    ap.add_argument("--rep", type=int, default=0)
    args = ap.parse_args()
    report = run(args.strategy, args.parcel_id, args.rep)
    print(render_markdown(report))
    print(f"\nzapisano: {load_config().paths.runs_dir / report.trace.run_id}.{{json,md}}")


if __name__ == "__main__":
    main()
