"""Settings of the index (specs 04 and 05): active embedding model and sizes of the chunks, in
`config/index.json`.

Unknown keys are rejected, so a typo fails at load time instead of being ignored.
"""

from pathlib import Path
from typing import Self

from pydantic import (
    BaseModel,
    ConfigDict,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveInt,
    model_validator,
)

from src.common.config import CONFIG_DIR, load_json_config


class EmbeddingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    dimensions: PositiveInt
    usd_per_million_tokens: NonNegativeFloat
    batch_size: PositiveInt


class FixedConfig(BaseModel):
    """Size of the `fixed` chunks, in characters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    chars: PositiveInt
    overlap: NonNegativeInt

    @model_validator(mode="after")
    def _overlap_is_smaller_than_the_chunk(self) -> Self:
        if self.overlap >= self.chars:
            raise ValueError("overlap must be under chars")
        return self


class IndexConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    embedding: EmbeddingConfig
    max_article_chars: PositiveInt
    max_parent_chars: PositiveInt
    fixed: FixedConfig


def load_index_config(directory: Path = CONFIG_DIR) -> IndexConfig:
    return load_json_config("index", IndexConfig, directory)
