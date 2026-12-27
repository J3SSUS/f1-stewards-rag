"""Settings of the index (spec 04): active embedding model and size limits, in `config/index.json`.

Unknown keys are rejected, so a typo fails at load time instead of being ignored.
"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, NonNegativeFloat, PositiveInt

from src.common.config import CONFIG_DIR, load_json_config


class EmbeddingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    dimensions: PositiveInt
    usd_per_million_tokens: NonNegativeFloat
    batch_size: PositiveInt


class IndexConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    embedding: EmbeddingConfig
    max_article_chars: PositiveInt
    max_parent_chars: PositiveInt


def load_index_config(directory: Path = CONFIG_DIR) -> IndexConfig:
    return load_json_config("index", IndexConfig, directory)
