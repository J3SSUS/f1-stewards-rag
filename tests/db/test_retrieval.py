import shutil

import pytest
from psycopg import errors

from scripts import db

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


@pytest.fixture
def issue_chunk(schema, chunk):
    """A `fixed` chunk of the issue of `chunk`."""
    (issue_id,) = schema.execute("select issue_id from regulation_issues").fetchone()
    return {**chunk, "article_id": None, "issue_id": issue_id, "chunking": "fixed"}


def test_a_chunk_cannot_have_an_issue_and_another_source(insert, chunk, issue_chunk):
    for other in ({"article_id": chunk["article_id"]}, {"decision_id": 1}):
        with pytest.raises(errors.CheckViolation, match="chunk_has_one_source"):
            insert("chunks", **{**issue_chunk, **other})


def test_only_a_fixed_chunk_can_come_from_an_issue(insert, issue_chunk):
    with pytest.raises(errors.CheckViolation, match="only_fixed_chunks_come_from_an_issue"):
        insert("chunks", **{**issue_chunk, "chunking": "structure"})


def test_the_chunk_of_an_issue_is_stored_once(insert, issue_chunk):
    insert("chunks", **issue_chunk)
    insert("chunks", **{**issue_chunk, "chunk_index": 1})
    with pytest.raises(errors.UniqueViolation):
        insert("chunks", **issue_chunk)


def test_deleting_a_chunk_or_an_article_deletes_their_pair(schema, insert, article, issue_chunk):
    first = insert("chunks", **issue_chunk)
    second = insert("chunks", **{**issue_chunk, "chunk_index": 1})
    (old,) = schema.execute("select article_id from articles").fetchone()
    new = insert("articles", **{**article, "ref": "34.15"})
    for chunk_id, article_id in ((first, old), (first, new), (second, old)):
        insert("chunk_articles", chunk_id=chunk_id, article_id=article_id)
    with pytest.raises(errors.UniqueViolation):
        insert("chunk_articles", chunk_id=first, article_id=old)
    schema.execute("delete from chunks where chunk_id = %s", (second,))
    schema.execute("delete from articles where article_id = %s", (old,))
    rows = schema.execute("select chunk_id, article_id from chunk_articles").fetchall()
    assert rows == [(first, new)]
    assert schema.execute("select count(*) from chunks").fetchone() == (1,)


def test_the_migration_keeps_the_chunks_already_loaded(empty_db, tmp_path):
    """0009 arrives when the index is full: its rows, ids and vectors stay the same."""
    for path in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if path.name < "0009":
            shutil.copy(path, tmp_path)
    db.migrate(empty_db, tmp_path)
    empty_db.execute(
        """insert into source_documents (kind, title, url, sha256)
           values ('regulation', 'Rules', 'https://example.com/r.pdf', 'r');
           insert into regulation_issues (doc_id, code, season, issue_no, effective_from)
           select doc_id, 'F1_SPORTING_REGULATIONS', 2025, '5', '2025-04-30' from source_documents;
           insert into articles (code, ref, text, text_sha256, valid_from_issue, valid_to_issue)
           select code, '34.14a', 'Release.', 'c', issue_id, issue_id from regulation_issues;
           insert into chunks (article_id, chunking, chunk_index, context_header, text)
           select article_id, 'structure', n, 'Header', 'Part ' || n
           from articles, generate_series(0, 2) n"""
    )
    empty_db.execute(
        "insert into chunk_embeddings select chunk_id, %s, %s from chunks", (MODEL, vector(0))
    )
    columns = "chunk_id, article_id, decision_id, chunking, chunk_index, context_header, text, tsv"
    queries = [
        f"select {columns} from chunks order by chunk_id",
        "select chunk_id, model, embedding::text from chunk_embeddings order by chunk_id",
    ]
    before = [empty_db.execute(query).fetchall() for query in queries]
    assert db.migrate(empty_db) == ["0009_fixed_chunks.sql"]
    assert [empty_db.execute(query).fetchall() for query in queries] == before
