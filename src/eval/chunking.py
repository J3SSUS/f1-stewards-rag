"""The four ways of chunking, compared in this machine with exact search (spec 05).

- `fixed` and `fixed_overlap`: 2,000 characters, with an overlap of 0 and of 300.
- `structure`: the chunks of the index.
- `structure_no_header`: the same without their context header. An article with no text of its own
  has nothing left, so it is not in this variant.

Only the chunks change: the questions, the model and the search are the same. The golden set
searches the regulations and the precedent set the decisions.
"""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from src.common.config import ROOT
from src.eval.metrics import Retrieved
from src.eval.vectors import VectorFile, estimate_tokens
from src.index.chunker import build_chunks
from src.index.config import FixedConfig, IndexConfig
from src.index.embedder import embedded_text
from src.index.fixed import Issue, build_fixed
from src.index.headers import ArticleVersion, Decision

DATA_DIR = ROOT / "data" / "eval"
OVERLAP = 300
VARIANTS = ("fixed", "fixed_overlap", "structure", "structure_no_header")
FIXED = VARIANTS[:2]
# Results kept of each question: enough to fill the token budget with very short chunks
DEPTH = 500


@dataclass(frozen=True)
class LocalChunk:
    text: str  # what is embedded and what a model would read
    article_ids: tuple[int, ...] = ()
    decision_id: int | None = None

    @property
    def tokens(self) -> int:
        """An estimate, the same for every variant."""
        return max(1, estimate_tokens([self.text]))


def build_variant(
    name: str,
    issues: Iterable[Issue],
    articles: Iterable[ArticleVersion],
    decisions: Iterable[Decision],
    config: IndexConfig,
) -> list[LocalChunk]:
    if name in FIXED:
        fixed = FixedConfig(chars=config.fixed.chars, overlap=OVERLAP if name != "fixed" else 0)
        return [
            LocalChunk(chunk.text, chunk.article_ids, chunk.decision_id)
            for chunk in build_fixed(issues, decisions, fixed)
        ]
    if name not in VARIANTS:
        raise ValueError(f"Unknown variant: {name}")
    return [
        LocalChunk(text, (chunk.article_id,) if chunk.article_id else (), chunk.decision_id)
        for chunk in build_chunks(articles, decisions, config)
        if (text := embedded_text(chunk) if name == "structure" else chunk.text).strip()
    ]


def write_chunks(chunks: Iterable[LocalChunk], directory: Path) -> None:
    """Only to look at them: a run builds them again from the database."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "chunks.jsonl").open("w", encoding="utf-8") as file:
        for chunk in chunks:
            file.write(json.dumps(vars(chunk), ensure_ascii=False) + "\n")


class ExactSearch:
    """Compares a question with every chunk of one kind."""

    def __init__(self, chunks: Sequence[LocalChunk], vectors: VectorFile) -> None:
        self.chunks = chunks
        self._matrix = vectors.matrix([chunk.text for chunk in chunks])

    def nearest(self, question: np.ndarray, limit: int = DEPTH) -> list[LocalChunk]:
        """From most to least similar; equal ones, in the order of the chunks."""
        order = np.argsort(-(self._matrix @ question), kind="stable")[:limit]
        return [self.chunks[i] for i in order]


def regulations(chunks: Iterable[LocalChunk]) -> list[LocalChunk]:
    return [chunk for chunk in chunks if chunk.decision_id is None]


def decisions_of(chunks: Iterable[LocalChunk]) -> list[LocalChunk]:
    return [chunk for chunk in chunks if chunk.decision_id is not None]


def as_retrieved(chunk: LocalChunk) -> Retrieved:
    """With the ids of the database: article ids, or the id of the decision."""
    items = chunk.article_ids if chunk.decision_id is None else (chunk.decision_id,)
    return Retrieved(frozenset(items), chunk.tokens)
