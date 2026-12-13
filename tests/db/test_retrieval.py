import pytest
from psycopg import errors

MODEL = "text-embedding-3-small"


def vector(position, dimensions=1536):
    """A made-up unit vector: 1 at `position` and 0 elsewhere."""
    return str([int(i == position) for i in range(dimensions)])


@pytest.fixture
def article_id(insert, article):
    return insert("articles", **article)


@pytest.fixture
def chunk(article_id):
    return {
        "article_id": article_id,
        "chunking": "structure",
        "chunk_index": 0,
        "context_header": "Sporting Regulations 2025, pit lane",
        "text": "Cars must not be released in an unsafe manner.",
    }


def test_chunk_needs_exactly_one_source(insert, chunk):
    with pytest.raises(errors.CheckViolation, match="chunk_has_one_source"):
        insert("chunks", **{**chunk, "article_id": None})
    # The check runs before the foreign key, so the decision does not need to exist
    with pytest.raises(errors.CheckViolation, match="chunk_has_one_source"):
        insert("chunks", **chunk, decision_id=1)


def test_chunk_is_stored_once(insert, chunk):
    insert("chunks", **chunk)
    insert("chunks", **{**chunk, "chunking": "fixed"})
    with pytest.raises(errors.UniqueViolation):
        insert("chunks", **chunk)


def test_embedding_dimensions_are_checked_per_model(insert, chunk):
    chunk_id = insert("chunks", **chunk)
    for dimensions in (1535, 1537, 3072):
        with pytest.raises(errors.CheckViolation, match="text_embedding_3_small_dimensions"):
            insert(
                "chunk_embeddings",
                chunk_id=chunk_id,
                model=MODEL,
                embedding=vector(0, dimensions),
            )
    insert("chunk_embeddings", chunk_id=chunk_id, model=MODEL, embedding=vector(0))
    insert("chunk_embeddings", chunk_id=chunk_id, model="another", embedding=vector(0, 384))


def test_deleting_an_article_deletes_its_chunks_and_embeddings(schema, insert, chunk):
    chunk_id = insert("chunks", **chunk)
    insert("chunk_embeddings", chunk_id=chunk_id, model=MODEL, embedding=vector(0))
    schema.execute("delete from articles")
    assert schema.execute("select count(*) from chunks").fetchone() == (0,)
    assert schema.execute("select count(*) from chunk_embeddings").fetchone() == (0,)


@pytest.mark.parametrize("question", ["unsafe release", "pit lane"])
def test_full_text_search_covers_the_text_and_its_header(schema, insert, chunk, question):
    chunk_id = insert("chunks", **chunk)
    insert("chunks", **{**chunk, "chunk_index": 1, "context_header": "Other", "text": "Flags."})
    rows = schema.execute(
        "select chunk_id from chunks where tsv @@ websearch_to_tsquery('english', %s)", (question,)
    )
    assert rows.fetchall() == [(chunk_id,)]


def test_vector_query_can_use_the_hnsw_index(schema, insert, chunk):
    ids = [insert("chunks", **{**chunk, "chunk_index": i}) for i in range(3)]
    for position, chunk_id in enumerate(ids):
        insert("chunk_embeddings", chunk_id=chunk_id, model=MODEL, embedding=vector(position))
    query = (
        f"select chunk_id from chunk_embeddings where model = '{MODEL}'"
        " order by embedding::extensions.vector(1536) operator(extensions.<=>)"
        f" '{vector(1)}'::extensions.vector(1536) limit 1"
    )
    # With three rows the planner prefers a full scan; the question is whether the index applies
    schema.execute("set enable_seqscan = off")
    schema.execute("set enable_sort = off")
    plan = "\n".join(row[0] for row in schema.execute("explain (costs off) " + query))
    assert "Index Scan using chunk_embeddings_text_embedding_3_small_idx" in plan
    assert schema.execute(query).fetchall() == [(ids[1],)]
