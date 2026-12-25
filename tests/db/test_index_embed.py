"""Vectors written on `db-test` with a fake client."""

import json

import pytest

from src.index import store
from src.index.chunker import Chunk
from src.index.config import load_index_config
from src.index.embedder import EmbeddingError, Usage, embed_chunks, embedded_text
from tests.index.fake_client import FakeClient, fake_vector

CONFIG = load_index_config().embedding.model_copy(update={"batch_size": 2})


@pytest.fixture
def stored(schema, insert, article):
    """Five stored chunks without vectors."""
    article_id = insert("articles", **article)
    chunks = [Chunk(article_id, None, index, "Header", f"Text {index}.") for index in range(5)]
    store.write_chunks(schema, store.Changes(new=chunks))
    return store.read_chunks(schema)


def _pending(conn):
    missing = store.without_vector(conn, CONFIG.model)
    return [row for row in store.read_chunks(conn) if row.chunk_id in missing]


def test_every_chunk_gets_its_own_vector(schema, stored):
    client, usage, progress = FakeClient(), Usage(), []
    embed_chunks(schema, client, stored, CONFIG, usage, lambda now: progress.append(now.chunks))
    assert [len(call) for call in client.calls] == [2, 2, 1]
    assert usage == Usage(chunks=5, tokens=50)
    assert progress == [2, 4, 5]
    vectors = dict(
        schema.execute(
            "select chunk_id, embedding::text from chunk_embeddings where model = %s",
            (CONFIG.model,),
        ).fetchall()
    )
    for row in stored:
        assert json.loads(vectors[row.chunk_id]) == fake_vector(embedded_text(row.chunk))


def test_a_build_stopped_halfway_embeds_only_what_is_missing(schema, stored):
    usage = Usage()
    with pytest.raises(ConnectionError):
        embed_chunks(schema, FakeClient(fail_at=3), stored, CONFIG, usage)
    assert usage == Usage(chunks=4, tokens=40)
    pending = _pending(schema)
    assert pending == stored[4:]

    client = FakeClient()
    embed_chunks(schema, client, pending, CONFIG, Usage())
    assert client.calls == [[embedded_text(stored[4].chunk)]]
    assert _pending(schema) == []


def test_a_wrong_dimension_stores_nothing(schema, stored):
    with pytest.raises(EmbeddingError):
        embed_chunks(schema, FakeClient(dimensions=512), stored, CONFIG, Usage())
    assert _pending(schema) == stored
