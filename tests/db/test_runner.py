import pytest

from scripts import db
from tests.db.conftest import check_address


@pytest.fixture
def migrations(tmp_path):
    """Two migrations; the second one only works after the first."""
    (tmp_path / "0002_second.sql").write_text("alter table one add column extra text;")
    (tmp_path / "0001_first.sql").write_text(
        "create table one (id int); create table two (id int);"
    )
    return tmp_path


def exists(conn, table):
    return conn.execute("select to_regclass(%s)", (table,)).fetchone()[0] is not None


def test_migrations_apply_in_order_and_are_recorded(empty_db, migrations):
    assert db.migrate(empty_db, migrations) == ["0001_first.sql", "0002_second.sql"]
    empty_db.execute("select extra from one")
    expected = {m.filename: m.sha256 for m in db.load_migrations(migrations)}
    assert db.read_history(empty_db) == expected


def test_second_run_does_nothing(empty_db, migrations):
    db.migrate(empty_db, migrations)
    before = empty_db.execute("select * from schema_migrations order by filename").fetchall()
    assert db.migrate(empty_db, migrations) == []
    after = empty_db.execute("select * from schema_migrations order by filename").fetchall()
    assert after == before


def test_failed_migration_leaves_no_trace_and_can_be_resumed(empty_db, migrations):
    broken = migrations / "0003_broken.sql"
    broken.write_text("create table three (id int); select * from missing;")
    with pytest.raises(db.MigrationError, match="0003_broken.sql"):
        db.migrate(empty_db, migrations)
    assert not exists(empty_db, "three")
    assert list(db.read_history(empty_db)) == ["0001_first.sql", "0002_second.sql"]

    broken.write_text("create table three (id int);")
    assert db.migrate(empty_db, migrations) == ["0003_broken.sql"]


def test_edited_migration_is_an_error(empty_db, migrations):
    db.migrate(empty_db, migrations)
    (migrations / "0001_first.sql").write_text("create table one (id bigint);")
    (migrations / "0003_third.sql").write_text("create table three (id int);")
    with pytest.raises(db.MigrationError, match="0001_first.sql was edited"):
        db.migrate(empty_db, migrations)
    assert not exists(empty_db, "three")


def test_deleted_migration_is_an_error(empty_db, migrations):
    db.migrate(empty_db, migrations)
    (migrations / "0002_second.sql").unlink()
    with pytest.raises(db.MigrationError, match="0002_second.sql was applied"):
        db.migrate(empty_db, migrations)


def test_status_lists_applied_and_pending_without_writing(empty_db, migrations, capsys):
    db.status(empty_db, migrations)
    assert capsys.readouterr().out.split() == [
        "pending", "0001_first.sql", "pending", "0002_second.sql",
    ]  # fmt: skip
    assert not exists(empty_db, "schema_migrations")

    db.migrate(empty_db, migrations)
    (migrations / "0003_third.sql").write_text("select 1;")
    capsys.readouterr()
    db.status(empty_db, migrations)
    assert capsys.readouterr().out.splitlines()[-1].split() == ["pending", "0003_third.sql"]


def test_command_line(empty_db_url, migrations, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", empty_db_url)
    monkeypatch.setattr(db, "load_migrations", lambda _: [db.Migration("0001.sql", b"select 1")])
    assert db.main(["migrate"]) == 0
    assert db.main(["migrate"]) == 0
    assert "Nothing to apply" in capsys.readouterr().out


# These tests need no database


def test_missing_database_url_is_reported(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "")
    assert db.main(["status"]) == 1
    assert "DATABASE_URL" in capsys.readouterr().err


@pytest.mark.parametrize("password", ["hunter2@x", "hunter2/x", "hunter2?x", "hunter2%zz"])
def test_malformed_url_does_not_reveal_the_password(password, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", f"postgresql://user:{password}@127.0.0.1:1/db")
    assert db.main(["status"]) == 1
    output = capsys.readouterr()
    assert "hunter2" not in output.out + output.err


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://postgres@db.example.com:5433/postgres",
        "postgresql://postgres@127.0.0.1:5432/postgres",
        "postgresql://postgres@127.0.0.1/postgres",
        "postgresql://postgres@127.0.0.1:5433/postgres?hostaddr=10.0.0.1",
        "postgresql://postgres@127.0.0.1:5433,db.example.com:5433/postgres",
    ],
)
def test_other_addresses_are_refused(url):
    with pytest.raises(RuntimeError, match="only run against"):
        check_address(url)
