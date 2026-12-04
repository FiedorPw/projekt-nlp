"""Typed access to config.yaml, so a typo in the file fails at start-up instead of mid-run."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from projekt_nlp.contract import ScenarioName

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = ROOT / "config.yaml"


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelConfig(_Section):
    name: str = Field(description="'provider:model', the format accepted by langchain init_chat_model")
    # None = provider default. Claude 5.x models reject non-default temperature.
    temperature: float | None = Field(default=None, ge=0)
    max_tokens: int = Field(gt=0)


class Models(_Section):
    experiment: ModelConfig
    annotation: ModelConfig

    @model_validator(mode="after")
    def _annotation_differs(self) -> Models:
        # Pre-annotating the reference set with the experiment model would grade the system
        # against its own answers.
        if self.annotation.name == self.experiment.name:
            raise ValueError("annotation model must differ from the experiment model")
        return self


class Limits(_Section):
    max_critic_iterations: int = Field(ge=0)
    retrieval_top_k: int = Field(gt=0)
    max_llm_calls_per_run: int = Field(gt=0)


class Thresholds(_Section):
    quote_match_min_ratio: float = Field(gt=0, le=1)
    zone_share_min: float = Field(ge=0, lt=1)


class Runs(_Section):
    repetitions: int = Field(gt=0)


class ScenarioAssumptions(_Section):
    storey_height_m: float = Field(gt=0)
    pum_ratio: float = Field(gt=0, le=1)


class Paths(_Section):
    snapshot_db: Path
    gold_dir: Path
    prompts_dir: Path
    runs_dir: Path

    @model_validator(mode="after")
    def _relative_to_repo(self) -> Paths:
        # Relative paths in config.yaml are relative to the repo root, not to the working directory.
        for name in ("snapshot_db", "gold_dir", "prompts_dir", "runs_dir"):
            path = getattr(self, name)
            if not path.is_absolute():
                setattr(self, name, ROOT / path)
        return self


class DataConfig(_Section):
    # SHA-256 of data/mpzp_warszawa.sqlite. Pinned in git so that everyone runs on byte-identical data.
    sqlite_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Config(_Section):
    prompt_version: str
    models: Models
    limits: Limits
    thresholds: Thresholds
    runs: Runs
    scenarios: dict[ScenarioName, ScenarioAssumptions]
    paths: Paths
    data: DataConfig

    @model_validator(mode="after")
    def _all_scenarios_present(self) -> Config:
        missing = set(ScenarioName) - set(self.scenarios)
        if missing:
            raise ValueError(f"scenarios missing in config: {sorted(m.value for m in missing)}")
        return self


def load_config(path: Path | str = DEFAULT_PATH) -> Config:
    with open(path, encoding="utf-8") as f:
        return Config.model_validate(yaml.safe_load(f))
