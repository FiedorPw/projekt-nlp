"""LangSmith tracing for graph runs.

LangGraph traces itself once the environment is set (see .env.example): every node, model call
and tool call lands in LangSmith under agent `LANGSMITH_AGENT_ID`, environment
`LANGSMITH_AGENT_ENVIRONMENT`. This module only adds what the environment cannot: per-run name,
tags and metadata (so runs can be filtered by strategy, parcel and prompt version), and a flush
before a short-lived process exits.
"""

import os
import warnings
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from langchain_core.runnables import RunnableConfig
from langchain_core.tracers.langchain import wait_for_all_tracers

from projekt_nlp.config import Config
from projekt_nlp.contract import Strategy

# Legacy destinations conflict with agent addressing (LANGSMITH_AGENT_ID).
_LEGACY_DESTINATIONS = ("LANGSMITH_PROJECT", "LANGCHAIN_PROJECT", "LANGCHAIN_SESSION")


def check_env() -> None:
    """Warn about a setup that would silently send traces nowhere or to the wrong place."""
    if os.environ.get("LANGSMITH_TRACING", "").lower() != "true":
        warnings.warn("LANGSMITH_TRACING is not 'true': this run will not be traced", stacklevel=2)
        return
    if not (os.environ.get("LANGSMITH_AGENT_ID") and os.environ.get("LANGSMITH_AGENT_ENVIRONMENT")):
        warnings.warn("set both LANGSMITH_AGENT_ID and LANGSMITH_AGENT_ENVIRONMENT", stacklevel=2)
    legacy = [v for v in _LEGACY_DESTINATIONS if os.environ.get(v)]
    if legacy:
        warnings.warn(f"remove {', '.join(legacy)}: it conflicts with LANGSMITH_AGENT_ID", stacklevel=2)


def run_config(
    strategy: Strategy,
    parcel_id: str,
    cfg: Config,
    *,
    rep: int = 0,
    run_name: str | None = None,
    tags: Sequence[str] = (),
    run_id: UUID | None = None,
) -> RunnableConfig:
    """Config passed to `graph.invoke` / `graph.stream`: root run name, tags, metadata, step limit.

    `run_id` becomes the id of the root run in LangSmith and of `RunTrace`, so a report can be
    looked up in LangSmith by the id stored in its JSON."""
    run_id = run_id or uuid4()
    return {
        "run_id": run_id,
        "run_name": run_name or f"{strategy.value}-{parcel_id}",
        "tags": [strategy.value, cfg.prompt_version, *tags],
        "metadata": {
            "strategy": strategy.value,
            "parcel_id": parcel_id,
            "rep": rep,
            "model": cfg.models.experiment.name,
            "prompt_version": cfg.prompt_version,
            "run_id": str(run_id),
            "started_at": datetime.now(UTC).isoformat(),
        },
        # Hard stop on graph steps; a loop that never ends fails instead of burning tokens.
        "recursion_limit": cfg.limits.max_llm_calls_per_run,
    }


def flush() -> None:
    """Block until queued traces are sent. Call before a script or test process exits."""
    wait_for_all_tracers()
