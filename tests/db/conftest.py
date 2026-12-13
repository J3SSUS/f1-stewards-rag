"""Fixtures for the database tests. They need the disposable Postgres of `docker-compose.yml`:

    docker compose --profile test up -d --wait db-test

The tests create and drop databases, so they refuse any address other than 127.0.0.1:5433.
"""

import contextlib
import os
import socket
import uuid

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from scripts import db

HOST, PORT = "127.0.0.1", 5433
DEFAULT_URL = f"postgresql://postgres:postgres@{HOST}:{PORT}/postgres"


def check_address(url: str) -> str:
    """Return the connection string if it points to the test database; raise if it does not."""
    fields = conninfo_to_dict(url)
    address = (fields.get("host"), str(fields.get("port")), fields.get("hostaddr", HOST))
    if address != (HOST, str(PORT), HOST):
        raise RuntimeError(f"The database tests only run against {HOST}:{PORT}")
    # Explicit, so that a PGHOSTADDR in the environment cannot redirect the connection
    return make_conninfo(url, hostaddr=HOST)


@pytest.fixture(scope="session")
def admin_url() -> str:
    url = check_address(os.environ.get("TEST_DATABASE_URL", DEFAULT_URL))
    try:
        socket.create_connection((HOST, PORT), timeout=2).close()
    except OSError:
        pytest.skip(f"No test database at {HOST}:{PORT}")
    # Roles survive the databases: start without them, so the migrations have to create them
    with psycopg.connect(url, autocommit=True) as admin:
        for role in db.ROLE_SETTINGS:
            with contextlib.suppress(errors.DependentObjectsStillExist):
                admin.execute(sql.SQL("drop role if exists {}").format(sql.Identifier(role)))
    return url


@pytest.fixture
def empty_db_url(admin_url):
    """Connection string of a new empty database, dropped at the end of the test."""
    name = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        try:
            yield make_conninfo(admin_url, dbname=name)
        finally:
            admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


@pytest.fixture
def empty_db(empty_db_url):
    with psycopg.connect(empty_db_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def schema(empty_db):
    """Connection to a new database with every migration of the repository applied."""
    db.migrate(empty_db)
    return empty_db


@pytest.fixture
def insert(schema):
    """Insert one row and return its first column, the id."""

    def _insert(table: str, **values):
        query = sql.SQL("insert into {} ({}) values ({}) returning *").format(
            sql.Identifier(table),
            sql.SQL(", ").join(map(sql.Identifier, values)),
            sql.SQL(", ").join(map(sql.Placeholder, values)),
        )
        return schema.execute(query, values).fetchone()[0]

    return _insert


@pytest.fixture
def issue(insert) -> dict:
    """Values of a regulation issue without section, ready to insert."""
    doc_id = insert(
        "source_documents",
        kind="regulation",
        title="2025 Sporting Regulations",
        url="https://example.com/regulations.pdf",
        sha256="regulations",
    )
    return {
        "doc_id": doc_id,
        "code": "F1_SPORTING_REGULATIONS",
        "season": 2025,
        "issue_no": "5",
        "effective_from": "2025-04-30",
    }


@pytest.fixture
def article(insert, issue) -> dict:
    """Values of an article version, ready to insert. Its issue is already stored."""
    issue_id = insert("regulation_issues", **issue)
    return {
        "code": "F1_SPORTING_REGULATIONS",
        "ref": "34.14 a)",
        "text": "Cars must be released safely.",
        "text_sha256": "c",
        "valid_from_issue": issue_id,
        "valid_to_issue": issue_id,
    }


@pytest.fixture
def event_id(insert):
    return insert("events", season=2026, name="Monaco Grand Prix")


@pytest.fixture
def document(insert, event_id):
    """Insert a document of the event and return its id."""

    def _document(number, kind="decision", **values):
        return insert(
            "source_documents",
            event_id=event_id,
            kind=kind,
            title=f"Document {number}",
            doc_number=number,
            url=f"https://example.com/{number}.pdf",
            **{"sha256": str(number), **values},
        )

    return _document


@pytest.fixture
def decision(document, event_id) -> dict:
    """Values of a decision, ready to insert. Its document is already stored."""
    return {
        "doc_id": document(80),
        "event_id": event_id,
        "doc_number": 80,
        "decision": "5 second time penalty.",
        "penalty_type": "time_penalty",
        "penalty_value": 5,
    }


@pytest.fixture
def role_urls(schema, empty_db_url):
    """Connection string of each role of the API, with its login enabled by `set_passwords`."""
    urls = {
        role: make_conninfo(empty_db_url, user=role, password=uuid.uuid4().hex)
        for role in db.ROLE_SETTINGS
    }
    db.set_passwords(schema, urls)
    yield urls
    for role in urls:
        schema.execute(
            sql.SQL("alter role {} with nologin password null").format(sql.Identifier(role))
        )
