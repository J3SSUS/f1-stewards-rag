"""Both searches and the sizes on `db-test`."""

import pytest
from pydantic import SecretStr

from src.common.config import Settings
from src.index import run, search, sizes, store
from src.index.chunker import Chunk
from src.index.config import load_index_config
from src.index.embedder import Usage, embed_chunks
from src.ingestion.run import connect
from tests.index.fake_client import FakeClient, fake_vector

CONFIG = load_index_config().embedding
UNSAFE = "Cars must not be released in an unsafe manner."
TEXTS = [UNSAFE, "Blue flags must be respected.", "The pit lane speed limit is 80 km/h."]
UNSAFE_VECTOR = fake_vector(f"Rules\n{UNSAFE}")


@pytest.fixture
def chunks(schema, insert, article):
    """Three embedded chunks, and the same text as a `fixed` chunk that no search should return."""
    article_id = insert("articles", **article)
    rows = [Chunk(article_id, None, index, "Rules", text) for index, text in enumerate(TEXTS)]
    store.write_chunks(schema, store.Changes(new=rows))
    embed_chunks(schema, FakeClient(), store.read_chunks(schema), CONFIG, Usage())
    fixed = insert(
        "chunks",
        article_id=article_id,
        chunking="fixed",
        chunk_index=0,
        context_header="Rules",
        text=UNSAFE,
    )
    insert("chunk_embeddings", chunk_id=fixed, model=CONFIG.model, embedding=str(UNSAFE_VECTOR))
    return rows


@pytest.fixture
def reader(chunks, role_urls):
    with connect(role_urls["rag_reader"]) as conn:
        yield conn


def test_the_vector_search_finds_the_nearest_chunk(reader):
    results = search.by_vector(reader, UNSAFE_VECTOR, CONFIG, 5)
    assert [result.text for result in results][0] == UNSAFE
    assert results[0].score == pytest.approx(1)
    assert len(results) == 3  # the fixed chunk is left out
    assert len(search.by_vector(reader, UNSAFE_VECTOR, CONFIG, 1)) == 1


def test_the_vector_search_widens_the_index_only_for_its_own_query(reader, monkeypatch):
    seen = []
    query = search.vector_query

    def spy(config):
        seen.append(reader.execute("select current_setting('hnsw.ef_search')").fetchone()[0])
        return query(config)

    monkeypatch.setattr(search, "vector_query", spy)
    search.by_vector(reader, UNSAFE_VECTOR, CONFIG, 1)
    assert seen == ["400"]
    assert reader.execute("select current_setting('hnsw.ef_search')").fetchone()[0] == "40"


def test_the_full_text_search_finds_other_forms_of_the_words(reader):
    results = search.by_text(reader, "unsafe release", 5)
    assert [result.text for result in results] == [UNSAFE]
    assert search.by_text(reader, "unsafe volcano", 5) == []


def _plan(conn, query, values):
    explain = b"explain (costs off) " + query.as_bytes(conn)
    return "\n".join(row[0] for row in conn.execute(explain, values))


def test_the_vector_search_can_use_its_index(reader):
    # With three rows the planner prefers a full scan; the question is whether the index applies
    reader.execute("set enable_seqscan = off")
    reader.execute("set enable_sort = off")
    values = {"vector": str(UNSAFE_VECTOR), "limit": 5}
    plan = _plan(reader, search.vector_query(CONFIG), values)
    assert "Index Scan using chunk_embeddings_text_embedding_3_small_idx" in plan


def test_the_full_text_search_uses_its_index(schema, reader):
    schema.execute(
        """insert into chunks (article_id, chunking, chunk_index, context_header, text)
           select article_id, 'structure', n, 'Rules',
                  'Flag ' || n || repeat(' of a chunk of usual size', 16)
           from articles, generate_series(100, 2100) as n"""
    )
    schema.execute("analyze chunks")
    plan = _plan(reader, search.TEXT_QUERY, {"query": "unsafe release", "limit": 5})
    assert "Bitmap Index Scan on chunks_tsv_idx" in plan


@pytest.mark.parametrize(("by", "calls"), [("text", 0), ("vector", 1)])
def test_the_command_needs_only_the_url_of_rag_reader(
    monkeypatch, chunks, role_urls, capsys, by, calls
):
    settings = Settings(
        _env_file=None,
        database_url=None,
        rag_reader_database_url=SecretStr(role_urls["rag_reader"]),
        openai_api_key=SecretStr("key"),
    )
    client = FakeClient()
    monkeypatch.setattr(run, "Settings", lambda: settings)
    monkeypatch.setattr(run, "new_client", lambda key: client)
    assert run.main(["search", "unsafe release", "--by", by, "--limit", "3"]) == 0
    printed = capsys.readouterr().out
    assert UNSAFE in printed
    assert f"results by {by}" in printed
    assert len(client.calls) == calls


def test_the_sizes_cover_every_table_and_index(schema, chunks):
    tables = {table.name: table for table in sizes.table_sizes(schema)}
    names = {
        name
        for (name,) in schema.execute("select tablename from pg_tables where schemaname = 'public'")
    }
    assert set(tables) == names
    assert "chunk_embeddings_text_embedding_3_small_idx" in tables["chunk_embeddings"].indexes
    for table in tables.values():
        (expected,) = schema.execute(
            "select pg_total_relation_size(%s::regclass)", (f"public.{table.name}",)
        ).fetchone()
        assert table.total == expected
    total = sizes.database_size(schema)
    assert total > sum(table.total for table in tables.values())
    assert sizes.format_sizes(total, list(tables.values())).endswith("of the 500 MB")
