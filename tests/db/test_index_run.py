"""The `build` command on `db-test`."""

import json

import pytest
from pydantic import SecretStr

from src.common.config import Settings
from src.index import run, store
from src.index.config import load_index_config
from tests.db.test_retrieval import MODEL, vector
from tests.index.fake_client import FakeClient

CONFIG = load_index_config()


def _count(conn, table):
    return conn.execute(f"select count(*) from {table}").fetchone()[0]


@pytest.fixture
def corpus(insert, article, decision):
    insert("articles", **article)
    insert("decisions", **decision)


@pytest.fixture
def client(monkeypatch):
    """The fake client that the command receives, whatever the key."""
    fake = FakeClient()
    monkeypatch.setattr(run, "new_client", lambda key: fake)
    return fake


@pytest.fixture
def reports(monkeypatch, tmp_path):
    """The reports written so far, oldest first. Never in `data/`."""
    build = run.build
    monkeypatch.setattr(run, "build", lambda *args: build(*args, report_dir=tmp_path))
    return lambda: [json.loads(path.read_text()) for path in sorted(tmp_path.iterdir())]


@pytest.fixture
def build(monkeypatch, empty_db_url, schema, client, reports):
    """Run the command against the test database, never with the settings of `.env`."""
    settings = Settings(
        _env_file=None, database_url=SecretStr(empty_db_url), openai_api_key=SecretStr("key")
    )
    monkeypatch.setattr(run, "Settings", lambda: settings)
    return lambda *args: run.main(["build", *args])


def test_build_without_yes_prints_the_plan_and_writes_nothing(
    schema, build, corpus, client, reports, capsys
):
    assert build() == 0
    printed = capsys.readouterr().out
    assert "to add: 2 (1 of articles, 1 of decisions)" in printed
    assert "F1 Sporting Regulations, in force from 2025-04-30 | 34.14 a)" in printed
    assert "to embed with text-embedding-3-small: 2 chunks" in printed
    assert "Nothing was written" in printed
    assert _count(schema, "chunks") == 0
    assert client.calls == []
    assert reports() == []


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


def test_build_with_yes_writes_embeds_and_reports(schema, build, corpus, client, reports):
    assert build("--yes") == 0
    assert (_count(schema, "chunks"), _count(schema, "chunk_embeddings")) == (2, 2)
    assert len(client.calls) == 1
    (report,) = reports()
    assert (report["added"], report["to_embed"], report["embedded"]) == (2, 2, 2)
    assert (report["tokens"], report["error"]) == (20, None)
    assert report["usd"] == pytest.approx(20 * 0.02 / 1_000_000)
    assert report["estimated_tokens"] > 0


def test_a_second_build_changes_nothing_and_calls_no_api(schema, build, corpus, client, capsys):
    build("--yes")
    before = schema.execute("select chunk_id from chunks order by 1").fetchall()
    capsys.readouterr()
    assert build("--yes") == 0
    assert "0 added, 0 changed, 0 deleted, 0 embedded, 0 tokens" in capsys.readouterr().out
    assert len(client.calls) == 1
    assert schema.execute("select chunk_id from chunks order by 1").fetchall() == before


def test_a_failed_build_is_reported_and_the_next_one_finishes(
    schema, build, corpus, client, reports
):
    client.fail_at = 1
    with pytest.raises(ConnectionError):
        build("--yes")
    assert (_count(schema, "chunks"), _count(schema, "chunk_embeddings")) == (2, 0)
    (report,) = reports()
    assert report["error"] == "ConnectionError: the API is down"
    assert (report["added"], report["embedded"]) == (2, 0)

    assert build("--yes") == 0
    assert _count(schema, "chunk_embeddings") == 2


def test_without_a_key_nothing_is_written(monkeypatch, schema, build, corpus, empty_db_url):
    settings = Settings(_env_file=None, database_url=SecretStr(empty_db_url), openai_api_key=None)
    monkeypatch.setattr(run, "Settings", lambda: settings)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        build("--yes")
    assert _count(schema, "chunks") == 0


def test_a_limited_build_writes_every_chunk_and_embeds_the_first_ones(
    schema, build, corpus, client, reports, capsys
):
    assert build("--yes", "--limit", "1") == 0
    assert (_count(schema, "chunks"), _count(schema, "chunk_embeddings")) == (2, 1)
    assert "1 chunks still without a vector" in capsys.readouterr().out
    (report,) = reports()
    assert (report["to_embed"], report["left"], report["embedded"]) == (1, 1, 1)

    assert build("--yes") == 0
    assert _count(schema, "chunk_embeddings") == 2
    assert [len(call) for call in client.calls] == [1, 1]
