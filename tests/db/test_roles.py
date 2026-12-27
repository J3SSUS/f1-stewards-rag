import uuid

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from scripts import db

READER_OBJECTS = {
    "v_decisions",
    "v_decision_citations",
    "v_articles",
    "v_freshness",
    "chunks",
    "chunk_articles",
    "chunk_embeddings",
    "articles",
    "app_settings",
    "showcase",
}
WRITER_TABLES = {"answer_traces", "feedback"}
TRACE = "insert into answer_traces (trace_id, question) values (%s, 'Why?')"


@pytest.fixture
def reader(role_urls):
    with psycopg.connect(role_urls["rag_reader"], autocommit=True) as conn:
        yield conn


@pytest.fixture
def writer(role_urls):
    with psycopg.connect(role_urls["rag_writer"], autocommit=True) as conn:
        yield conn


@pytest.fixture
def relations(schema):
    """{name: first column} of every table and view of public."""
    found = dict(
        schema.execute(
            "select c.relname, a.attname from pg_class c join pg_attribute a"
            " on a.attrelid = c.oid and a.attnum = 1"
            " where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p', 'v')"
        )
    )
    assert len(found) == 22  # 17 tables, 4 views and schema_migrations
    return found


@pytest.fixture
def tables(relations):
    return {name: column for name, column in relations.items() if not name.startswith("v_")}


def run(conn, statement, **names):
    names = {key: sql.Identifier(value) for key, value in names.items()}
    return conn.execute(sql.SQL(statement).format(**names))


def denied(conn, statement, **names):
    with pytest.raises(errors.InsufficientPrivilege):
        run(conn, statement, **names)


def test_reader_reads_its_list_and_nothing_else(reader, relations):
    assert READER_OBJECTS < set(relations)
    for name in relations:
        if name in READER_OBJECTS:
            run(reader, "select * from {name}", name=name)
        else:
            denied(reader, "select * from {name}", name=name)


def test_reader_sees_the_rows(reader, insert, decision, article):
    """Row Level Security without a policy would return no rows instead of an error."""
    decision_id = insert("decisions", **decision)
    insert("decision_citations", decision_id=decision_id, code="ISC", ref="Article 2 d)")
    article_id = insert("articles", **article)
    chunk_id = insert(
        "chunks",
        article_id=article_id,
        chunking="structure",
        chunk_index=0,
        context_header="Pit lane",
        text="Release",
    )
    vector = str([1] + [0] * 1535)
    model = "text-embedding-3-small"
    insert("chunk_embeddings", chunk_id=chunk_id, model=model, embedding=vector)
    insert("chunk_articles", chunk_id=chunk_id, article_id=article_id)
    insert("showcase", question="Why?", answer="Because.")
    for name in READER_OBJECTS:
        assert len(run(reader, "select * from {name}", name=name).fetchall()) == 1, name
    resolution = reader.execute("select resolution from v_decision_citations").fetchone()
    assert resolution == ("unresolved",)
    nearest = reader.execute(
        "select chunk_id from chunk_embeddings order by embedding <=> %s::vector", (vector,)
    )
    assert nearest.fetchone() == (chunk_id,)


def test_reader_cannot_write_even_without_read_only_transactions(reader, schema, relations, tables):
    assert reader.execute("show default_transaction_read_only").fetchone() == ("on",)
    reader.execute("set default_transaction_read_only = off")
    for name, column in tables.items():
        denied(reader, "insert into {name} default values", name=name)
        denied(reader, "update {name} set {column} = default", name=name, column=column)
        denied(reader, "delete from {name}", name=name)
        denied(reader, "truncate {name}", name=name)
        denied(reader, "drop table {name}", name=name)
    denied(reader, "create table public.mine (id int)")
    denied(reader, "create schema mine")
    for name in relations:  # The views too
        privileges = "insert, update, delete, truncate, references, trigger"
        row = schema.execute(
            "select has_table_privilege('rag_reader', %s, %s)", (f"public.{name}", privileges)
        )
        assert row.fetchone() == (False,), name


def test_reader_queries_are_cancelled_after_five_seconds(reader):
    assert reader.execute("show statement_timeout").fetchone() == ("5s",)
    with pytest.raises(errors.QueryCanceled, match="statement timeout"):
        reader.execute("select pg_sleep(8)")


def test_writer_inserts_traces_and_feedback(writer, schema):
    trace_id = uuid.uuid4()
    writer.execute(TRACE, (trace_id,))
    writer.execute(
        "insert into feedback (trace_id, question, rating, comment) values (%s, 'Why?', -1, 'No')",
        (trace_id,),
    )
    assert schema.execute("select trace_id, reviewed from feedback").fetchall() == [
        (trace_id, False)
    ]


@pytest.mark.parametrize("column", ["reviewed", "promoted_to_eval"])
def test_writer_cannot_set_the_review_columns(writer, column):
    trace_id = uuid.uuid4()
    writer.execute(TRACE, (trace_id,))
    statement = sql.SQL(
        "insert into feedback (trace_id, question, rating, {}) values (%s, 'Why?', 1, true)"
    )
    with pytest.raises(errors.InsufficientPrivilege):
        writer.execute(statement.format(sql.Identifier(column)), (trace_id,))


def test_writer_can_do_nothing_else(writer, relations, tables):
    for name in relations:
        denied(writer, "select * from {name}", name=name)
    for name, column in tables.items():
        denied(writer, "update {name} set {column} = default", name=name, column=column)
        denied(writer, "delete from {name}", name=name)
        denied(writer, "truncate {name}", name=name)
        denied(writer, "drop table {name}", name=name)
        if name not in WRITER_TABLES:
            denied(writer, "insert into {name} default values", name=name)
    with pytest.raises(errors.InsufficientPrivilege):
        writer.execute(TRACE + " returning question", (uuid.uuid4(),))
    denied(writer, "create table public.mine (id int)")


# set-passwords


def test_roles_cannot_log_in_before_their_password_is_set(schema):
    roles = "select rolname, rolcanlogin from pg_roles where rolname like 'rag\\_%' order by 1"
    assert schema.execute(roles).fetchall() == [("rag_reader", False), ("rag_writer", False)]


def test_set_passwords_command(schema, empty_db_url, role_urls, monkeypatch, capsys):
    new = {role: make_conninfo(url, password=f"new-{role}") for role, url in role_urls.items()}
    monkeypatch.setenv("DATABASE_URL", empty_db_url)
    # The user format of the Supabase pooler is accepted
    for role, url in new.items():
        pooler_url = make_conninfo(url, user=f"{role}.project")
        monkeypatch.setenv(db.ROLE_SETTINGS[role].upper(), pooler_url)
    assert db.main(["set-passwords"]) == 0

    for role in new:
        with psycopg.connect(new[role]) as conn:
            assert conn.execute("select current_user").fetchone() == (role,)
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(role_urls[role])
    output = capsys.readouterr()
    for url in (empty_db_url, *new.values()):
        assert conninfo_to_dict(url)["password"] not in (output.out + output.err).split()
    assert "new-" not in output.out + output.err


def test_set_passwords_rejects_the_url_of_another_user(schema, empty_db_url):
    with pytest.raises(db.MigrationError, match="RAG_READER_DATABASE_URL must be rag_reader"):
        db.set_passwords(schema, {"rag_reader": empty_db_url})


# Supabase


def test_migrations_work_in_a_database_like_supabase(admin_url):
    """The owner is not a superuser, and the Data API roles get privileges by default."""
    roles = ("rag_reader", "rag_writer", "anon", "authenticated", "migrator")
    name = f"test_{uuid.uuid4().hex}"
    url = make_conninfo(admin_url, dbname=name, user="migrator", password="migrator")
    with psycopg.connect(admin_url, autocommit=True) as admin:
        for role in roles:
            run(admin, "drop role if exists {role}", role=role)
        admin.execute("create role anon; create role authenticated")
        admin.execute("create role migrator login createrole password 'migrator'")
        run(admin, "create database {name} owner migrator", name=name)
        try:
            # Supabase lets its `postgres` user install pgvector; here only a superuser can
            with psycopg.connect(make_conninfo(admin_url, dbname=name), autocommit=True) as conn:
                conn.execute("create schema extensions authorization migrator")
                conn.execute("create extension vector with schema extensions")
            with psycopg.connect(url, autocommit=True) as conn:
                conn.execute(
                    "alter default privileges in schema public"
                    " grant all on tables to anon, authenticated"
                )
                assert len(db.migrate(conn)) == len(db.load_migrations())
                conn.execute("create table public.later (id int)")
                privileges = "select, insert, update, delete, truncate, references, trigger"
                open_tables = conn.execute(
                    "select r.rolname, c.relname from pg_class c, pg_roles r"
                    " where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'v')"
                    " and r.rolname in ('anon', 'authenticated')"
                    " and has_table_privilege(r.oid, c.oid, %s)",
                    (privileges,),
                )
                assert open_tables.fetchall() == []
                reader = make_conninfo(url, user="rag_reader", password="reader")
                db.set_passwords(conn, {"rag_reader": reader})
                with psycopg.connect(reader) as reader_conn:
                    reader_conn.execute("select * from v_decisions")
        finally:
            run(admin, "drop database {name} with (force)", name=name)
            for role in roles:
                run(admin, "drop role if exists {role}", role=role)
