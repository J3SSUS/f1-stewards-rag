import uuid

import pytest
from psycopg import errors, sql


@pytest.fixture
def feedback(insert):
    trace_id = insert("answer_traces", trace_id=uuid.uuid4(), question="What is B1.6.2a?")
    return {"trace_id": trace_id, "question": "What is B1.6.2a?", "rating": 1}


def test_the_llm_switch_starts_off_and_every_other_table_is_empty(schema):
    assert schema.execute("select key, value from app_settings").fetchall() == [
        ("llm_enabled", False)
    ]
    tables = schema.execute(
        "select tablename from pg_tables where schemaname = 'public'"
        " and tablename not in ('app_settings', 'schema_migrations')"
    ).fetchall()
    assert len(tables) == 15  # 16 in the data model, with app_settings
    for (table,) in tables:
        count = sql.SQL("select count(*) from {}").format(sql.Identifier(table))
        assert schema.execute(count).fetchone() == (0,), table


@pytest.mark.parametrize("rating", [-1, 1])
def test_rating_accepts_thumbs_up_and_down(schema, insert, feedback, rating):
    insert("feedback", **{**feedback, "rating": rating})
    row = schema.execute("select rating, reviewed, promoted_to_eval from feedback").fetchone()
    assert row == (rating, False, False)


@pytest.mark.parametrize("rating", [-2, 0, 2])
def test_rating_rejects_other_values(insert, feedback, rating):
    with pytest.raises(errors.CheckViolation):
        insert("feedback", **{**feedback, "rating": rating})


def test_comment_length_is_limited(insert, feedback):
    insert("feedback", **feedback, comment="a" * 2000)
    with pytest.raises(errors.CheckViolation):
        insert("feedback", **feedback, comment="a" * 2001)


def test_feedback_needs_an_existing_trace(insert, feedback):
    with pytest.raises(errors.ForeignKeyViolation):
        insert("feedback", **{**feedback, "trace_id": uuid.uuid4()})


def test_new_run_is_running(schema, insert):
    insert("ingestion_runs", mode="backfill", window_from="2022-01-01", window_to="2026-12-13")
    row = schema.execute("select status, new_docs, finished_at from ingestion_runs").fetchone()
    assert row == ("running", 0, None)
