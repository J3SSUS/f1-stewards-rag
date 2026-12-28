"""Vector search over the `fixed` chunks: the naive RAG baseline (spec 05).

A LangChain retriever over our own SQL, with a connection of `rag_reader`. There is no full-text
search, version filter or reranker: those are E7.

`source` picks what is searched, the regulations or the decisions. The search is exact: the HNSW
index missed one in five of the nearest chunks of the regulations, which repeat each article in
many issues (see `DECISIONS.md`). `exact=False` uses the index, to measure that again.
"""

from collections.abc import Callable, Sequence
from typing import Any, Literal

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from psycopg import sql

from src.index.config import EmbeddingConfig
from src.index.search import EF_SEARCH
from src.index.store import FIXED

Source = Literal["regulations", "decisions"]
_FILTERS = {
    "regulations": sql.SQL("c.issue_id is not null"),
    "decisions": sql.SQL("c.decision_id is not null"),
}


def fixed_query(config: EmbeddingConfig, source: Source) -> sql.Composed:
    """The partial HNSW index is used only if the query repeats its model filter and its cast, so
    both are written in the query and not sent as parameters."""
    return sql.SQL(
        """select chunk_id, decision_id, text, 1 - distance as score,
                  array(select article_id from chunk_articles covered
                        where covered.chunk_id = nearest.chunk_id order by article_id)
           from (
               select c.chunk_id, c.decision_id, c.text,
                      e.embedding::vector({size}) <=> %(vector)s::vector({size}) as distance
               from chunk_embeddings e
               join chunks c on c.chunk_id = e.chunk_id
               where e.model = {model} and c.chunking = {chunking} and {source}
               order by e.embedding::vector({size}) <=> %(vector)s::vector({size})
               limit %(k)s
           ) nearest
           order by distance"""
    ).format(
        size=sql.Literal(config.dimensions),
        model=sql.Literal(config.model),
        chunking=sql.Literal(FIXED),
        source=_FILTERS[source],
    )


class FixedChunkRetriever(BaseRetriever):
    """The `k` chunks most similar to a question, best first.

    The metadata of a document has `chunk_id`, `score` and either `article_ids`, the article
    versions that the chunk covers, or `decision_id`.
    """

    conn: Any  # of `rag_reader`, in autocommit mode
    embed_query: Callable[[str], Sequence[float]]
    config: EmbeddingConfig
    source: Source
    k: int = 10
    exact: bool = True  # compare with every chunk of the source, instead of using the index

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        vector = "[" + ",".join(f"{value:.9g}" for value in self.embed_query(query)) + "]"
        # The pipeline sends everything in one trip to the server
        with self.conn.pipeline(), self.conn.transaction():
            if self.exact:
                self.conn.execute("set local enable_indexscan = off")
            else:
                # The index filters after it searches: go on until there are `k` results
                self.conn.execute("set local hnsw.iterative_scan = strict_order")
                self.conn.execute(
                    sql.SQL("set local hnsw.ef_search = {}").format(sql.Literal(EF_SEARCH))
                )
            # Never prepared: a stored plan ignores the settings above, so an exact search could
            # run with the plan of the index
            cursor = self.conn.execute(
                fixed_query(self.config, self.source),
                {"vector": vector, "k": self.k},
                prepare=False,
            )
        documents = []
        for chunk_id, decision_id, text, score, article_ids in cursor.fetchall():
            metadata = {"chunk_id": chunk_id, "score": score}
            if decision_id is None:
                metadata["article_ids"] = article_ids
            else:
                metadata["decision_id"] = decision_id
            documents.append(Document(page_content=text, metadata=metadata))
        return documents
