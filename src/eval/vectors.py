"""Vectors kept in local files, so that each text is paid for once (spec 05).

A `VectorFile` is a folder with two files that only grow: `vectors.f32`, one row of 32-bit floats
per text, and `sha256.txt`, the hash of each text in the same order. A batch is written as soon as
it arrives. If a run stops between the two files, the rows without a hash are dropped when the
folder is opened again.
"""

import hashlib
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
from pathlib import Path

import numpy as np

from src.index.config import EmbeddingConfig
from src.index.embedder import CHARS_PER_TOKEN, Usage, embed

PARALLEL = 4  # requests at the same time


def text_key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class VectorFile:
    def __init__(self, directory: Path, config: EmbeddingConfig) -> None:
        self.config = config
        # The model is in the path: vectors of two models are not comparable
        self.directory = directory / config.model
        self._keys, self._vectors = self.directory / "sha256.txt", self.directory / "vectors.f32"
        keys = self._keys.read_text().split() if self._keys.is_file() else []
        self._row_bytes = 4 * config.dimensions
        rows = self._vectors.stat().st_size // self._row_bytes if self._vectors.is_file() else 0
        self._place = {key: row for row, key in enumerate(keys[:rows])}
        if len(self._place) != min(len(keys), rows):
            raise ValueError(f"{self._keys} has a repeated text: delete the folder")

    def missing(self, texts: Iterable[str]) -> list[str]:
        """The texts without a vector, each one once."""
        return [text for text in dict.fromkeys(texts) if text_key(text) not in self._place]

    def add(self, texts: Sequence[str], vectors: Sequence[Sequence[float]]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        rows = np.asarray(vectors, dtype="<f4")
        start = len(self._place)
        with self._vectors.open("r+b" if self._vectors.is_file() else "wb") as file:
            file.truncate(start * self._row_bytes)
            file.seek(0, 2)
            file.write(rows.tobytes())
        keys = [*self._place, *map(text_key, texts)]
        with self._keys.open("w") as file:
            file.write("".join(f"{key}\n" for key in keys))
        self._place = {key: row for row, key in enumerate(keys)}

    def matrix(self, texts: Sequence[str]) -> np.ndarray:
        """One row per text, of length 1, so that a product of two rows is their cosine."""
        stored = np.fromfile(self._vectors, dtype="<f4").reshape(-1, self.config.dimensions)
        rows = stored[[self._place[text_key(text)] for text in texts]]
        return rows / np.linalg.norm(rows, axis=1, keepdims=True)


def estimate_tokens(texts: Iterable[str]) -> int:
    return round(sum(map(len, texts)) / CHARS_PER_TOKEN)


def embed_missing(file: VectorFile, texts: Iterable[str], client, usage: Usage) -> None:
    """Embed what is missing. `usage` grows with every group of batches that is stored."""
    batches = batched(file.missing(texts), file.config.batch_size)
    with ThreadPoolExecutor(PARALLEL) as pool:
        for group in batched(batches, PARALLEL):
            answers = pool.map(lambda batch: embed(client, list(batch), file.config), group)
            for batch, (vectors, tokens) in zip(group, answers, strict=True):
                file.add(batch, vectors)
                usage.chunks += len(batch)
                usage.tokens += tokens
