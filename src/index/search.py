"""Manual queries over the index, to look at it before there is an evaluation (spec 04).

They run as `rag_reader`, the role of the API. There is no fusion, no version-in-force filter and
no reranker here: those belong to the retrievers of E7.
"""

from dataclasses import dataclass

from psycopg import sql
from psycopg.rows import class_row

from src.index.config import EmbeddingConfig
from src.index.store import CHUNKING

# How many candidates the HNSW index keeps while it searches. With the default, 40, it missed all
# of the 10 nearest chunks of a real question; with 400 it agrees with an exact search, in 4 ms.
# With 800 the planner prefers to read the whole table.
EF_SEARCH = 400


@dataclass(frozen=True)
class Result:
    chunk_id: int
    article_id: int | None
    decision_id: int | None
    context_header: str
    text: str
    score: float  # cosine similarity, or the rank of the full-text search


def vector_query(config: EmbeddingConfig) -> sql.Composed:
    """The partial HNSW index is used only if the query repeats its model filter and its cast, so
    both are written in the query and not sent as parameters."""
    return sql.SQL(
        """select c.chunk_id, c.article_id, c.decision_id, c.context_header, c.text,
                  1 - (e.embedding::vector({size}) <=> %(vector)s::vector({size})) as score
           from chunk_embeddings e
           join chunks c on c.chunk_id = e.chunk_id
           where e.model = {model} and c.chunking = {chunking}
           order by e.embedding::vector({size}) <=> %(vector)s::vector({size})
           limit %(limit)s"""
    ).format(
        size=sql.Literal(config.dimensions),
        model=sql.Literal(config.model),
        chunking=sql.Literal(CHUNKING),
    )


# Every word of the query must appear; "quotes", OR and -word work as in a web search
TEXT_QUERY = sql.SQL(
    """select chunk_id, article_id, decision_id, context_header, text,
              ts_rank_cd(tsv, query) as score
       from chunks, websearch_to_tsquery('english', %(query)s) as query
       where tsv @@ query and chunking = {chunking}
       order by score desc, chunk_id
       limit %(limit)s"""
).format(chunking=sql.Literal(CHUNKING))


def by_vector(conn, vector: list[float], config: EmbeddingConfig, limit: int) -> list[Result]:
    with conn.transaction(), conn.cursor(row_factory=class_row(Result)) as cursor:
        # The index filters after it searches: go on until there are enough rows
        cursor.execute("set local hnsw.iterative_scan = strict_order")
        cursor.execute(sql.SQL("set local hnsw.ef_search = {}").format(sql.Literal(EF_SEARCH)))
        return cursor.execute(
            vector_query(config), {"vector": str(vector), "limit": limit}
        ).fetchall()


def by_text(conn, query: str, limit: int) -> list[Result]:
    with conn.cursor(row_factory=class_row(Result)) as cursor:
        return cursor.execute(TEXT_QUERY, {"query": query, "limit": limit}).fetchall()
