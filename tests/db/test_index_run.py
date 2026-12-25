"""The `build` command on `db-test`."""

import pytest
from pydantic import SecretStr

from src.common.config import Settings
from src.index import run, store
from src.index.config import load_index_config
from tests.db.test_retrieval import MODEL, vector

CONFIG = load_index_config()


@pytest.fixture
def corpus(insert, article, decision):
    insert("articles", **article)
    insert("decisions", **decision)


@pytest.fixture
def build(monkeypatch, empty_db_url, schema):
    """Run the command against the test database, never with the settings of `.env`."""
    settings = Settings(_env_file=None, database_url=SecretStr(empty_db_url))
    monkeypatch.setattr(run, "Settings", lambda: settings)
    return lambda *args: run.main(["build", *args])


def test_build_without_yes_prints_the_plan_and_writes_nothing(schema, build, corpus, capsys):
    assert build() == 0
    printed = capsys.readouterr().out
    assert "to add: 2 (1 of articles, 1 of decisions)" in printed
    assert "F1 Sporting Regulations, in force from 2025-04-30 | 34.14 a)" in printed
    assert "to embed with text-embedding-3-small: 2 chunks" in printed
    assert "Nothing was written" in printed
    assert schema.execute("select count(*) from chunks").fetchone() == (0,)


def test_the_session_without_yes_cannot_write(monkeypatch, build, corpus):
    def write(conn, config):
        conn.execute("insert into app_settings (key, value) values ('x', 'true')")

    monkeypatch.setattr(run, "make_plan", write)
    with pytest.raises(Exception, match="read-only transaction"):
        build()


def test_a_stored_chunk_without_a_vector_is_still_to_embed(schema, insert, corpus):
    store.write_chunks(schema, run.make_plan(schema, CONFIG).changes)
    chunk_id = schema.execute("select min(chunk_id) from chunks").fetchone()[0]
    insert("chunk_embeddings", chunk_id=chunk_id, model=MODEL, embedding=vector(0))
    plan = run.make_plan(schema, CONFIG)
    assert not plan.changes
    assert len(plan.to_embed) == 1
