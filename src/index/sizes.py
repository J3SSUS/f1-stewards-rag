"""The size of the database against the limit of the free plan of Supabase (spec 04)."""

from dataclasses import dataclass

LIMIT_MB = 500
MB = 1024 * 1024


@dataclass(frozen=True)
class Size:
    name: str
    data: int  # rows, with the long values that Postgres stores apart (TOAST)
    indexes: dict[str, int]

    @property
    def total(self) -> int:
        return self.data + sum(self.indexes.values())


def database_size(conn) -> int:
    return conn.execute("select pg_database_size(current_database())").fetchone()[0]


def table_sizes(conn) -> list[Size]:
    """Every table of `public`, the largest first."""
    indexes: dict[int, dict[str, int]] = {}
    for table, name, size in conn.execute(
        """select i.indrelid, c.relname, pg_relation_size(c.oid)
           from pg_index i
           join pg_class c on c.oid = i.indexrelid
           where c.relnamespace = 'public'::regnamespace
           order by 3 desc, 2"""
    ):
        indexes.setdefault(table, {})[name] = size
    tables = [
        Size(name, data, indexes.get(oid, {}))
        for oid, name, data in conn.execute(
            """select oid, relname, pg_table_size(oid) from pg_class
               where relnamespace = 'public'::regnamespace and relkind = 'r'"""
        )
    ]
    return sorted(tables, key=lambda table: (-table.total, table.name))


def format_sizes(total: int, tables: list[Size]) -> str:
    lines = [f"{'table or index':<66}{'MB':>9}"]
    for table in tables:
        lines.append(f"{table.name:<66}{table.total / MB:>9.2f}")
        lines.append(f"{'  rows':<66}{table.data / MB:>9.2f}")
        lines += [f"{'  ' + name:<66}{size / MB:>9.2f}" for name, size in table.indexes.items()]
    rest = total - sum(table.total for table in tables)
    lines.append(f"{'system tables and other schemas':<66}{rest / MB:>9.2f}")
    lines.append(f"{'database':<66}{total / MB:>9.2f}")
    lines.append(f"{total / MB / LIMIT_MB:.1%} of the {LIMIT_MB} MB")
    return "\n".join(lines)
