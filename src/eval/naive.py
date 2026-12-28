"""Runs the naive RAG retriever on the questions of a set (spec 05).

The vectors of the questions are already in `data/eval/queries`, so the latency is that of the
search alone, seen from this machine, without the embedding of the question. It is measured on the
first questions, one at a time; the others go through several connections at once.
"""

import contextlib
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from queue import SimpleQueue

import numpy as np
from langchain_core.documents import Document

from src.eval.chunking import LocalChunk, as_retrieved
from src.eval.metrics import Retrieved
from src.index.config import EmbeddingConfig
from src.retrieval.vector import FixedChunkRetriever, Source

TIMED = 100  # questions of each set searched one at a time
CONNECTIONS = 4
CHECKED = 100  # questions of each set on which the index is compared with the exact search
FIRST = 10  # results of each question that are compared
# Two results this close are a tie. Issues repeat their text, so ties are common
TIE = 1e-6


class TooFewResults(Exception):
    """There were not `k` chunks to return."""


def as_ranking(documents: Sequence[Document]) -> list[Retrieved]:
    return [
        as_retrieved(
            LocalChunk(
                document.page_content,
                tuple(document.metadata.get("article_ids", ())),
                document.metadata.get("decision_id"),
            )
        )
        for document in documents
    ]


class NaiveRag:
    """`connect` opens a connection of `rag_reader`."""

    def __init__(
        self, connect: Callable[[], object], config: EmbeddingConfig, vectors: Mapping[str, object]
    ) -> None:
        self._connect, self._config, self._vectors = connect, config, vectors

    def _retriever(self, conn, source: Source, k: int, exact: bool = True) -> FixedChunkRetriever:
        return FixedChunkRetriever(
            conn=conn,
            embed_query=self._vectors.__getitem__,
            config=self._config,
            source=source,
            k=k,
            exact=exact,
        )

    def rankings(
        self, texts: Sequence[str], source: Source, k: int
    ) -> tuple[list[list[Retrieved]], list[float]]:
        """The ranking of each question, in order, and the milliseconds of the timed ones."""
        with contextlib.ExitStack() as stack:
            idle: SimpleQueue = SimpleQueue()
            for _ in range(CONNECTIONS if len(texts) > TIMED else 1):
                idle.put(self._retriever(stack.enter_context(self._connect()), source, k))

            def search(text: str) -> tuple[list[Retrieved], float]:
                retriever = idle.get()
                try:
                    start = time.perf_counter()
                    documents = retriever.invoke(text)
                    elapsed = 1000 * (time.perf_counter() - start)
                finally:
                    idle.put(retriever)
                if len(documents) != k:
                    raise TooFewResults(f"{len(documents)} results from {source}, not {k}")
                return as_ranking(documents), elapsed

            timed = [search(text) for text in texts[:TIMED]]
            with ThreadPoolExecutor(CONNECTIONS) as pool:
                others = list(pool.map(search, texts[TIMED:]))
        return [ranking for ranking, _ in timed + others], [elapsed for _, elapsed in timed]

    def index_agreement(self, texts: Sequence[str], source: Source) -> float:
        """The share of the nearest chunks that the HNSW index finds. The retriever does not use
        it: this says whether another one could. Results as similar as the
        last exact one count too: which of several copies comes back is up to chance."""
        shares = []
        with self._connect() as conn:
            index = self._retriever(conn, source, FIRST, exact=False)
            exact = self._retriever(conn, source, FIRST)
            for text in texts:
                last = exact.invoke(text)[-1].metadata["score"]
                found = [document.metadata["score"] for document in index.invoke(text)]
                shares.append(sum(score >= last - TIE for score in found) / FIRST)
        return float(np.mean(shares))
