"""Database migrations: apply `supabase/migrations/*.sql` in order and record what was applied.

    uv run python -m scripts.db status     # applied and pending migrations
    uv run python -m scripts.db migrate    # apply the pending ones
    uv run python -m scripts.db set-passwords    # enable login for rag_reader and rag_writer

Connects with `DATABASE_URL`. Each file runs in its own transaction, together with its row in
`schema_migrations`, so a failed migration leaves nothing behind. For that reason a migration
must not contain `begin` or `commit`. There is no rollback: a mistake is fixed with a new file.

`set-passwords` takes the password of each role from its own URL in `.env` and never prints it.
"""

import argparse
import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from src.common.config import ROOT, Settings

MIGRATIONS_DIR = ROOT / "supabase" / "migrations"

# Role of the API: setting that holds its connection URL
ROLE_SETTINGS = {
    "rag_reader": "rag_reader_database_url",
    "rag_writer": "rag_writer_database_url",
}

CREATE_HISTORY = """
create table if not exists public.schema_migrations (
    filename   text primary key,
    sha256     text not null,
    applied_at timestamptz not null default now()
);
alter table public.schema_migrations enable row level security;
"""


class MigrationError(Exception):
    """A problem to show to the user without a traceback."""


@dataclass(frozen=True)
class Migration:
    filename: str
    sql: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.sql).hexdigest()


def load_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    return [Migration(path.name, path.read_bytes()) for path in sorted(directory.glob("*.sql"))]


def read_history(conn: psycopg.Connection) -> dict[str, str]:
    """Return {filename: sha256} of the applied migrations, without creating anything."""
    if conn.execute("select to_regclass('public.schema_migrations')").fetchone()[0] is None:
        return {}
    return dict(
        conn.execute("select filename, sha256 from public.schema_migrations order by filename")
    )


def check_history(migrations: list[Migration], history: dict[str, str]) -> None:
    """Raise if an applied file was edited or deleted: the repository no longer describes the
    database."""
    current = {migration.filename: migration.sha256 for migration in migrations}
    edited = [name for name, sha in history.items() if name in current and current[name] != sha]
    deleted = [name for name in history if name not in current]
    problems = [f"{name} was edited after it was applied" for name in edited]
    problems += [f"{name} was applied but its file is missing" for name in deleted]
    if problems:
        raise MigrationError("; ".join(problems) + ". Restore it and add a new migration instead.")


def migrate(conn: psycopg.Connection, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply the pending migrations and return their names. `conn` must be in autocommit mode."""
    migrations = load_migrations(directory)
    history = read_history(conn)
    check_history(migrations, history)
    applied = []
    for migration in migrations:
        if migration.filename in history:
            continue
        try:
            with conn.transaction():
                conn.execute(CREATE_HISTORY)
                conn.execute(migration.sql)
                conn.execute(
                    "insert into public.schema_migrations (filename, sha256) values (%s, %s)",
                    (migration.filename, migration.sha256),
                )
        except psycopg.Error as error:
            raise MigrationError(
                f"{migration.filename} failed and was rolled back: {error}"
            ) from error
        applied.append(migration.filename)
        print(f"applied  {migration.filename}")
    return applied


def status(conn: psycopg.Connection, directory: Path = MIGRATIONS_DIR) -> None:
    migrations = load_migrations(directory)
    history = read_history(conn)
    for migration in migrations:
        print(
            f"{'applied' if migration.filename in history else 'pending':<8} {migration.filename}"
        )
    check_history(migrations, history)


def set_passwords(conn: psycopg.Connection, urls: dict[str, str]) -> None:
    """Enable login for each role with the password of its URL. `urls` maps role to URL."""
    passwords = {}
    for role, url in urls.items():
        name = ROLE_SETTINGS[role].upper()
        fields = parse_url(url, name)
        # The Supabase pooler expects the user as <role>.<project-ref>
        if fields["user"].split(".")[0] != role:
            raise MigrationError(f"The user of {name} must be {role} or {role}.<project-ref>")
        if not fields.get("password"):
            raise MigrationError(f"{name} has no password")
        passwords[role] = fields["password"]
    try:
        with conn.transaction():
            for role, password in passwords.items():
                # Hashed here, so the password never reaches the server or its logs
                hashed = conn.pgconn.encrypt_password(
                    password.encode(), role.encode(), b"scram-sha-256"
                ).decode()
                conn.execute(
                    sql.SQL("alter role {} with login password {}").format(
                        sql.Identifier(role), sql.Literal(hashed)
                    )
                )
    except psycopg.errors.UndefinedObject:
        raise MigrationError("The roles do not exist yet. Run migrate first.") from None
    except psycopg.Error as error:
        raise MigrationError(
            f"The passwords were not changed: {error.diag.message_primary}"
        ) from None
    for role in passwords:
        print(f"login enabled  {role}")


def parse_url(url: str, name: str) -> dict[str, str]:
    """Split a connection URL. `name` is the setting that holds it, for the messages."""
    # A special character that is not URL-encoded moves part of the password into another field,
    # and the driver would print that field in its error message.
    malformed = MigrationError(
        f"{name} is not a valid connection URL. "
        "Special characters in the password must be URL-encoded."
    )
    try:
        fields = conninfo_to_dict(url)
    except psycopg.ProgrammingError:
        raise malformed from None
    if not fields.get("user") or "@" in str(fields.get("host", "")):
        raise malformed
    return fields


def connect(url: str, name: str) -> psycopg.Connection:
    """Open an autocommit connection. `name` is the setting that holds `url`, for the messages."""
    parse_url(url, name)
    try:
        # No prepared statements: the Supabase pooler does not keep them in transaction mode
        return psycopg.connect(url, autocommit=True, prepare_threshold=None, connect_timeout=15)
    except psycopg.OperationalError as error:
        raise MigrationError(f"Could not connect with {name}: {error}") from None


def read_url(settings: Settings, name: str) -> str:
    secret = getattr(settings, name)
    if secret is None or not secret.get_secret_value():
        raise MigrationError(f"Missing required setting: {name.upper()}. See .env.example.")
    return secret.get_secret_value()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.db", description="Database migrations")
    parser.add_argument("command", choices=["migrate", "status", "set-passwords"])
    args = parser.parse_args(argv)

    settings = Settings()
    try:
        with connect(read_url(settings, "database_url"), "DATABASE_URL") as conn:
            if args.command == "status":
                status(conn)
            elif args.command == "set-passwords":
                urls = {role: read_url(settings, name) for role, name in ROLE_SETTINGS.items()}
                set_passwords(conn, urls)
            elif not migrate(conn):
                print("Nothing to apply")
    except MigrationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
