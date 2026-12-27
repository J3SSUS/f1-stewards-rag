"""Settings of the evaluation (spec 05), in `config/eval.json`.

Unknown keys are rejected, so a typo fails at load time instead of being ignored.
"""

from datetime import date
from pathlib import Path
from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    PositiveFloat,
    PositiveInt,
    model_validator,
)

from src.common.config import CONFIG_DIR, load_json_config


class TokenPrices(BaseModel):
    """USD per million tokens. `cache_write` is the price of the 5-minute cache."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input: NonNegativeFloat
    cache_write: NonNegativeFloat
    cache_read: NonNegativeFloat
    output: NonNegativeFloat


class LongContextConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    effort: Literal["low", "medium", "high", "xhigh", "max"]
    issues: tuple[str, ...] = Field(min_length=1)  # `issue_no` of Section B, 2026
    questions_per_set: PositiveInt
    pilot_questions: PositiveInt
    max_results: PositiveInt
    usd_per_million: TokenPrices
    max_usd: PositiveFloat

    @model_validator(mode="after")
    def _pilot_is_part_of_the_sample(self) -> Self:
        if self.pilot_questions > self.questions_per_set:
            raise ValueError("pilot_questions cannot be over questions_per_set")
        return self


class EvalConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    k: tuple[PositiveInt, ...] = Field(min_length=1)
    main_k: PositiveInt
    token_budget: PositiveInt
    held_out_from: date  # the first day of the held-out events
    long_context: LongContextConfig

    @model_validator(mode="after")
    def _main_k_is_measured(self) -> Self:
        if self.main_k not in self.k:
            raise ValueError("main_k must be one of k")
        return self


def load_eval_config(directory: Path = CONFIG_DIR) -> EvalConfig:
    return load_json_config("eval", EvalConfig, directory)
