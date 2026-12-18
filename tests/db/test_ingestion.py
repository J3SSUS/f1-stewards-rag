"""Migration 0007: what the ingestion of decisions needs from the schema (spec 02)."""

import pytest
from psycopg import errors


def test_parse_error_starts_empty_and_accepts_text(schema, document):
    doc_id = document(12)
    assert schema.execute(
        "select parse_error from source_documents where doc_id = %s", (doc_id,)
    ).fetchone() == (None,)
    schema.execute(
        "update source_documents set parse_error = %s where doc_id = %s",
        ("decision without a Decision field", doc_id),
    )
    assert schema.execute(
        "select parse_error from source_documents where doc_id = %s", (doc_id,)
    ).fetchone() == ("decision without a Decision field",)


@pytest.mark.parametrize("mode", ["backfill", "incremental", "reparse"])
def test_run_modes(insert, mode):
    insert("ingestion_runs", mode=mode, window_from="2022-01-01", window_to="2026-12-31")


def test_other_run_modes_are_rejected(insert):
    with pytest.raises(errors.CheckViolation):
        insert("ingestion_runs", mode="resume", window_from="2022-01-01", window_to="2026-12-31")
