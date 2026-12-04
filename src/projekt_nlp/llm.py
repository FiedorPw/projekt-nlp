"""Model construction, prompt loading and validated structured calls, shared by every agent."""

import time
from dataclasses import dataclass, field

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, ValidationError

from projekt_nlp.config import Config, ModelConfig
from projekt_nlp.contract import AgentName, StepTrace


def make_model(m: ModelConfig) -> BaseChatModel:
    # temperature=None leaves it out of the request (Claude 5.x rejects a non-default value).
    return init_chat_model(m.name, max_tokens=m.max_tokens, temperature=m.temperature)


def load_prompt(cfg: Config, name: str) -> str:
    """prompts/<prompt_version>/<name>.md: prompts are versioned files, not strings in code."""
    return (cfg.paths.prompts_dir / cfg.prompt_version / f"{name}.md").read_text(encoding="utf-8")


@dataclass
class Usage:
    """Running cost of one agent step; turned into a StepTrace at the end of the node."""

    agent: AgentName
    iteration: int = 0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    _t0: float = field(default_factory=time.perf_counter)

    def add(self, msg: BaseMessage) -> None:
        meta = getattr(msg, "usage_metadata", None) or {}
        self.llm_calls += 1
        self.input_tokens += meta.get("input_tokens", 0)
        self.output_tokens += meta.get("output_tokens", 0)

    def step(self) -> StepTrace:
        return StepTrace(
            agent=self.agent,
            iteration=self.iteration,
            llm_calls=self.llm_calls,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            duration_s=time.perf_counter() - self._t0,
        )


def structured[T: BaseModel](
    model: BaseChatModel, schema: type[T], system: str, user: str, usage: Usage, retries: int = 2
) -> T:
    """Call the model for a `schema` object. On a validation error (e.g. a contract rule such as
    "numeric value needs a unit") the error goes back to the model, which answers again."""
    bound = model.with_structured_output(schema, method="json_schema", include_raw=True)
    messages: list[BaseMessage] = [SystemMessage(system), HumanMessage(user)]
    for attempt in range(retries + 1):
        out = bound.invoke(messages)
        raw: AIMessage = out["raw"]
        usage.add(raw)
        error = out["parsing_error"]
        if error is None:
            return out["parsed"]
        if attempt == retries:
            raise error
        detail = str(error.errors() if isinstance(error, ValidationError) else error)[:2000]
        messages += [raw, HumanMessage(f"Odpowiedź nie przeszła walidacji. Popraw ją:\n{detail}")]
    raise AssertionError("unreachable")
