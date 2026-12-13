import pytest
from psycopg import errors

FILE = {"url": "https://example.com/a.pdf", "sha256": "a"}


@pytest.fixture
def issue(insert):
    doc_id = insert("source_documents", kind="regulation", title="2025 Sporting", **FILE)
    return {
        "doc_id": doc_id,
        "code": "F1_SPORTING_REGULATIONS",
        "season": 2025,
        "issue_no": "5",
        "effective_from": "2025-04-30",
    }


def test_every_public_table_has_row_level_security(schema):
    tables = dict(
        schema.execute(
            "select relname, relrowsecurity from pg_class"
            " where relnamespace = 'public'::regnamespace and relkind in ('r', 'p')"
        )
    )
    assert "events" in tables
    assert [name for name, enabled in tables.items() if not enabled] == []


def test_pgvector_is_recent_enough(schema):
    version = schema.execute("select extversion from pg_extension where extname = 'vector'")
    assert tuple(map(int, version.fetchone()[0].split("."))) >= (0, 8, 0)


@pytest.mark.parametrize("missing", ["url", "sha256"])
def test_published_document_needs_its_file(insert, missing):
    with pytest.raises(errors.CheckViolation, match="published_document_has_file"):
        insert("source_documents", kind="decision", title="Doc 1", **{**FILE, missing: None})


def test_recalled_documents_need_no_file(insert):
    insert("source_documents", kind="decision", title="Doc 1", status="recalled")
    insert("source_documents", kind="decision", title="Doc 2", status="recalled")


def test_same_file_is_stored_once_and_a_new_hash_is_a_new_version(insert):
    insert("source_documents", kind="decision", title="Doc 1", **FILE)
    insert("source_documents", kind="decision", title="Doc 1", **{**FILE, "sha256": "b"})
    with pytest.raises(errors.UniqueViolation):
        insert("source_documents", kind="decision", title="Doc 1", **FILE)


def test_issue_without_section_is_stored_once(insert, issue):
    insert("regulation_issues", **issue)
    with pytest.raises(errors.UniqueViolation):
        insert("regulation_issues", **issue)


def test_article_version_is_stored_once_per_issue(insert, issue):
    issue_id = insert("regulation_issues", **issue)
    article = {
        "code": "F1_SPORTING_REGULATIONS",
        "ref": "34.14 a)",
        "text": "Cars must be released safely.",
        "text_sha256": "c",
        "valid_from_issue": issue_id,
        "valid_to_issue": issue_id,
    }
    insert("articles", **article)
    with pytest.raises(errors.UniqueViolation):
        insert("articles", **article)
