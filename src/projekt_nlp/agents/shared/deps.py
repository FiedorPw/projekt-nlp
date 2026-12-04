"""What every agent node needs: config, snapshot, model, and helpers to show the resolution."""

from dataclasses import dataclass, field

from langchain_core.language_models import BaseChatModel

from projekt_nlp.config import Config
from projekt_nlp.contract import ActType, PlanContext
from projekt_nlp.llm import make_model
from projekt_nlp.tools.paragraphs import Unit
from projekt_nlp.tools.snapshot import Snapshot, open_snapshot

MAX_UNIT_CHARS = 3000
MAX_PROMPT_CHARS = 40_000


@dataclass
class Deps:
    cfg: Config
    snap: Snapshot = field(init=False)
    model: BaseChatModel = field(init=False)

    def __post_init__(self) -> None:
        self.snap = open_snapshot(self.cfg.paths.snapshot_db)
        self.model = make_model(self.cfg.models.experiment)

    def text_ids(self, ctx: PlanContext) -> tuple[int, ...]:
        """Resolution in force plus its amendments: the texts constraints may be quoted from."""
        if ctx.resolution is None:
            return ()
        amendments = [a.uchwala_id for a in ctx.related_acts if a.typ is ActType.ZMIANA]
        return (ctx.resolution.uchwala_id, *amendments)

    def units(self, ctx: PlanContext) -> list[Unit]:
        return [u for i in self.text_ids(ctx) for u in self.snap.units(i)]


def format_units(units: list[Unit], limit: int = MAX_PROMPT_CHARS) -> str:
    """Fragments as the model sees them: section label, page, header of the §, text."""
    parts: list[str] = []
    total = 0
    for u in dict.fromkeys(units):  # dedupe, keep order
        body = u.text if len(u.text) <= MAX_UNIT_CHARS else u.text[:MAX_UNIT_CHARS] + " [...]"
        head = "" if u.text.startswith("§") else f"(nagłówek: {u.header[:200]})\n"
        part = f"### {u.section} (s. {u.page})\n{head}{body}"
        if total + len(part) > limit:
            parts.append("[... pozostałe fragmenty pominięte ze względu na długość]")
            break
        parts.append(part)
        total += len(part)
    return "\n\n".join(parts)
