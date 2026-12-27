"""Embeds chunks in batches and counts the tokens (spec 04).

`embed` asks for one batch and checks the answer: one vector per text, in order, with the
dimensions of the configuration. `embed_chunks` stores each batch in its own transaction, so a
build that stops halfway keeps the paid batches, and the next one embeds only what is missing.

The retries are those of the OpenAI client: rate limits, server errors and lost connections, with
a growing wait or the one the server asks for.
"""

from collections.abc import Callable
from dataclasses import dataclass
from itertools import batched

from src.index.chunker import Chunk
from src.index.config import EmbeddingConfig
from src.index.store import StoredChunk, write_vectors

# Usual for English. Only for the estimate: the API returns the real count
CHARS_PER_TOKEN = 4
MAX_RETRIES = 8  # about 40 s of waiting in total
TIMEOUT = 60


class EmbeddingError(Exception):
    """The API answered something that cannot be stored."""


@dataclass
class Usage:
    chunks: int = 0
    tokens: int = 0


def new_client(api_key: str, **options):
    from openai import OpenAI  # imported here: only the build and the search need the package

    return OpenAI(api_key=api_key, max_retries=MAX_RETRIES, timeout=TIMEOUT, **options)


def embedded_text(chunk: Chunk) -> str:
    """A `fixed` chunk has no header."""
    return f"{chunk.context_header}\n{chunk.text}" if chunk.context_header else chunk.text


def estimate_tokens(chunks: list[Chunk]) -> int:
    return round(sum(len(embedded_text(chunk)) for chunk in chunks) / CHARS_PER_TOKEN)


def cost(tokens: int, usd_per_million_tokens: float) -> float:
    return tokens * usd_per_million_tokens / 1_000_000


def embed(client, texts: list[str], config: EmbeddingConfig) -> tuple[list[list[float]], int]:
    """The vector of each text, in the same order, and the tokens used."""
    response = client.embeddings.create(model=config.model, input=texts)
    data = sorted(response.data, key=lambda item: item.index)
    if [item.index for item in data] != list(range(len(texts))):
        raise EmbeddingError(f"{len(texts)} texts were sent and {len(data)} vectors came back")
    vectors = [item.embedding for item in data]
    for vector in vectors:
        if len(vector) != config.dimensions:
            raise EmbeddingError(
                f"{config.model} returned {len(vector)} dimensions, not {config.dimensions}"
            )
    return vectors, response.usage.total_tokens


def embed_chunks(
    conn,
    client,
    pending: list[StoredChunk],
    config: EmbeddingConfig,
    usage: Usage,
    on_batch: Callable[[Usage], None] = lambda usage: None,
) -> None:
    """Embed and store the chunks. `usage` is updated on every batch, so that a build that fails
    can still report what it paid for."""
    for batch in batched(pending, config.batch_size):
        vectors, tokens = embed(client, [embedded_text(row.chunk) for row in batch], config)
        usage.tokens += tokens
        ids = [row.chunk_id for row in batch]
        write_vectors(conn, config.model, list(zip(ids, vectors, strict=True)))
        usage.chunks += len(batch)
        on_batch(usage)
