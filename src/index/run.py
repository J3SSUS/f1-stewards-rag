"""Index commands (specs 04 and 05).

    uv run python -m src.index.run build [--yes] [--limit 100]
    uv run python -m src.index.run search "unsafe release" [--by text] [--limit 5]
    uv run python -m src.index.run sizes

`build` computes the chunks of every article version and decision, both the ones of `structure`
and the `fixed` ones of the baselines, and compares them with the stored ones. Without `--yes` it
prints what would change, with the estimated tokens and cost, writes nothing (the session is
read-only) and calls no API.

With `--yes` it writes the differences and embeds every chunk without a vector for the active
model, and saves a report in `data/reports/index-<date and time>.json`, also when it fails.
Running it again continues where it stopped, and with nothing to do it calls no API. `--limit`
embeds only the first chunks, to try a small load first: every chunk is still written.

It connects with `DATABASE_URL` and refuses the URLs of `rag_reader` and `rag_writer`.

`search` runs one query by vector (default) or by full text, as `rag_reader`. By vector it embeds
the query, a paid call of a few tokens. `sizes` prints the size of every table and index against
the 500 MB of the free plan, in a read-only session.
"""

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from src.common.config import ROOT, Settings
from src.index import search, sizes, store
from src.index.chunker import build_chunks
from src.index.config import IndexConfig, load_index_config
from src.index.embedder import Usage, cost, embed, embed_chunks, estimate_tokens, new_client
from src.index.fixed import build_fixed
from src.index.headers import cut_at_word
from src.ingestion.run import check_url, connect

REPORT_DIR = ROOT / "data" / "reports"
SHOWN = 300  # characters of the text of a search result
LISTED = 10  # chunks named for each kind of change
PROGRESS = 10  # batches between two lines of progress


@dataclass
class Plan:
    changes: store.Changes
    to_embed: list[store.AnyChunk]  # new, changed, or stored without a vector for the active model
    oversized: list[store.AnyChunk]


def make_plan(conn, config: IndexConfig) -> Plan:
    articles, decisions = store.read_articles(conn), store.read_decisions(conn)
    chunks = build_chunks(articles, decisions, config)
    fixed = store.in_stored_order(
        build_fixed(store.read_issues(conn, articles), decisions, config.fixed)
    )
    changes = store.compare([*chunks, *fixed], [*store.read_chunks(conn), *store.read_fixed(conn)])
    pending = store.without_vector(conn, config.embedding.model)
    return Plan(
        changes=changes,
        to_embed=[
            *changes.new,
            *(chunk for _, chunk in changes.changed),
            *(row.chunk for row in changes.unchanged if row.chunk_id in pending),
        ],
        # A decision is one chunk whatever its length
        oversized=[c for c in chunks if c.article_id and len(c.text) > config.max_article_chars],
    )


@dataclass
class Report:
    model: str
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None
    added: int = 0
    changed: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unchanged: int = 0
    oversized: list[str] = field(default_factory=list)
    to_embed: int = 0
    left: int = 0  # without a vector because of --limit
    estimated_tokens: int = 0
    estimated_usd: float = 0
    embedded: int = 0
    tokens: int = 0
    usd: float = 0

    def write(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"index-{self.started_at:%Y%m%d-%H%M%S}.json"
        path.write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False, default=str), encoding="utf-8"
        )
        return path


def build(
    conn,
    plan: Plan,
    config: IndexConfig,
    client,
    limit: int | None = None,
    report_dir: Path = REPORT_DIR,
) -> Report:
    """Write the plan and embed what has no vector, or only the first `limit` chunks of it. The
    report is saved even if it fails."""
    embedding, usage = config.embedding, Usage()
    report = Report(
        model=embedding.model,
        started_at=datetime.now(UTC),
        oversized=[label(chunk) for chunk in plan.oversized],
    )

    def progress(now: Usage) -> None:
        if now.chunks % (PROGRESS * embedding.batch_size) == 0:
            print(f"  {now.chunks:,} of {report.to_embed:,} chunks, {now.tokens:,} tokens")

    try:
        changes = plan.changes
        store.write_chunks(conn, changes)
        report.added = len(changes.new)
        report.changed = [label(chunk) for _, chunk in changes.changed]
        report.deleted = [label(row.chunk) for row in changes.deleted]
        report.unchanged = len(changes.unchanged)
        if plan.to_embed:
            pending = store.read_pending(conn, embedding.model)
            report.left = len(pending[limit:]) if limit else 0
            pending = pending[:limit]
            report.to_embed = len(pending)
            report.estimated_tokens = estimate_tokens([row.chunk for row in pending])
            report.estimated_usd = cost(report.estimated_tokens, embedding.usd_per_million_tokens)
            embed_chunks(conn, client, pending, embedding, usage, progress)
    except BaseException as error:  # also Ctrl-C: the batches so far are stored and paid
        report.error = f"{type(error).__name__}: {error}"
        raise
    finally:
        report.finished_at = datetime.now(UTC)
        report.embedded, report.tokens = usage.chunks, usage.tokens
        report.usd = cost(usage.tokens, embedding.usd_per_million_tokens)
        print(f"report: {report.write(report_dir)}")
    return report


def label(chunk: store.AnyChunk) -> str:
    """The first two lines of the header: source and reference, or event and penalty. A `fixed`
    chunk has no header: its source and number."""
    if store.chunking_of(chunk) == store.FIXED:
        source = f"issue {chunk.issue_id}" if chunk.issue_id else f"decision {chunk.decision_id}"
        return f"fixed | {source} | part {chunk.chunk_index}"
    name = " | ".join(chunk.context_header.split("\n")[:2])
    return f"{name} | part {chunk.chunk_index}" if chunk.chunk_index else name


def print_plan(plan: Plan, config: IndexConfig) -> None:
    changes = plan.changes
    for name, chunks in (
        ("to add", changes.new),
        ("to change", [chunk for _, chunk in changes.changed]),
        ("to delete", [row.chunk for row in changes.deleted]),
        ("unchanged", [row.chunk for row in changes.unchanged]),
    ):
        fixed = sum(store.chunking_of(chunk) == store.FIXED for chunk in chunks)
        articles = sum(chunk.article_id is not None for chunk in chunks)
        print(
            f"{name}: {len(chunks):,} ({articles:,} of articles, "
            f"{len(chunks) - articles - fixed:,} of decisions, {fixed:,} fixed)"
        )
        if name != "unchanged":
            _print_names(chunks)
    print(f"over {config.max_article_chars:,} characters: {len(plan.oversized)}")
    _print_names(plan.oversized)
    tokens = estimate_tokens(plan.to_embed)
    usd = cost(tokens, config.embedding.usd_per_million_tokens)
    print(
        f"to embed with {config.embedding.model}: {len(plan.to_embed):,} chunks, "
        f"about {tokens:,} tokens, {usd:.4f} USD"
    )


def _print_names(chunks: list[store.AnyChunk]) -> None:
    for chunk in chunks[:LISTED]:
        print(f"  - {label(chunk)}")
    if len(chunks) > LISTED:
        print(f"  - and {len(chunks) - LISTED:,} more")


def run_search(query: str, by: str, limit: int, settings: Settings, config: IndexConfig) -> int:
    settings.require("rag_reader_database_url")
    vector = None
    if by == "vector":
        settings.require("openai_api_key")
        client = new_client(settings.openai_api_key.get_secret_value())
        (vector,), _ = embed(client, [query], config.embedding)
    with connect(settings.rag_reader_database_url.get_secret_value()) as conn:
        if vector is None:
            results = search.by_text(conn, query, limit)
        else:
            results = search.by_vector(conn, vector, config.embedding, limit)
    for number, result in enumerate(results, 1):
        source = (
            f"article:{result.article_id}"
            if result.article_id
            else f"decision:{result.decision_id}"
        )
        print(f"{number}. {result.score:.3f} {source}")
        print("   " + result.context_header.replace("\n", "\n   "))
        print("   > " + cut_at_word(" ".join(result.text.split()), SHOWN) + "\n")
    print(f"{len(results)} results by {by}")
    return 0


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.index.run")
    commands = parser.add_subparsers(dest="command", required=True)
    build_command = commands.add_parser("build")
    build_command.add_argument("--yes", action="store_true", help="write and call the paid API")
    build_command.add_argument("--limit", type=positive, help="embed only the first chunks")
    search_command = commands.add_parser("search")
    search_command.add_argument("query")
    search_command.add_argument("--by", choices=("vector", "text"), default="vector")
    search_command.add_argument("--limit", type=positive, default=5)
    commands.add_parser("sizes")
    args = parser.parse_args(argv)

    config = load_index_config()
    settings = Settings()
    if args.command == "search":
        return run_search(args.query, args.by, args.limit, settings, config)
    settings.require("database_url")
    url = settings.database_url.get_secret_value()
    check_url(url, settings)
    with connect(url) as conn:
        if args.command == "sizes" or not args.yes:
            conn.execute("set default_transaction_read_only = on")
        if args.command == "sizes":
            print(sizes.format_sizes(sizes.database_size(conn), sizes.table_sizes(conn)))
            return 0
        plan = make_plan(conn, config)
        print_plan(plan, config)
        if not args.yes:
            print("Nothing was written. Use --yes to write and embed")
            return 0
        client = None
        if plan.to_embed:  # before writing anything
            settings.require("openai_api_key")
            client = new_client(settings.openai_api_key.get_secret_value())
        report = build(conn, plan, config, client, args.limit)
    print(
        f"{report.added:,} added, {len(report.changed):,} changed, {len(report.deleted):,} "
        f"deleted, {report.embedded:,} embedded, {report.tokens:,} tokens, {report.usd:.6f} USD"
    )
    if report.left:
        print(f"{report.left:,} chunks still without a vector")
    return 0


if __name__ == "__main__":
    sys.exit(main())
