"""State shared by all nodes of the LangGraph run.

Each agent reads what it needs and writes only its own fields. The graph of a strategy decides
the order; the state stays the same for every strategy.
"""

import operator
from typing import Annotated

from pydantic import BaseModel, Field

from projekt_nlp.contract import Constraint, Feedback, PlanContext, Report, StepTrace


class RunState(BaseModel):
    parcel_id: str

    # Written by the Sources agent.
    context: PlanContext | None = None

    # Append-only log of what extractors produced. The reducer (operator.add) is what lets two
    # extractors run in parallel (strategy P) without overwriting each other, and what keeps
    # corrections from later loop iterations (strategy SL) next to the originals.
    extracted: Annotated[list[Constraint], operator.add] = Field(default_factory=list)

    # Written only by the Critic, so plain overwrite: the reviewed, merged list with statuses,
    # and the feedback of the latest review.
    reviewed: list[Constraint] = Field(default_factory=list)
    feedback: list[Feedback] = Field(default_factory=list)
    iteration: int = 0
    # How much of `extracted` the Critic has already reviewed; the next pass looks only at the rest.
    reviewed_upto: int = 0

    # Cost of every step, appended by each node.
    steps: Annotated[list[StepTrace], operator.add] = Field(default_factory=list)

    # Written by the Report agent.
    report: Report | None = None
