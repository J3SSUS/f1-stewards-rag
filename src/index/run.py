"""Index commands (spec 04).

    uv run python -m src.index.run build

`build` computes the chunks of every article version and decision and compares them with the
stored ones. It prints what would change, with the estimated tokens and cost, writes nothing (the
session is read-only) and calls no API.

It connects with `DATABASE_URL` and refuses the URLs of `rag_reader` and `rag_writer`.
"""

import argparse
import sys
from dataclasses import dataclass

from src.common.config import Settings
from src.index import store
from src.index.chunker import Chunk, build_chunks
from src.index.config import IndexConfig, load_index_config
from src.index.embedder import cost, estimate_tokens
from src.ingestion.run import check_url, connect

LISTED = 10  # chunks named for each kind of change


@dataclass
class Plan:
    changes: store.Changes
    to_embed: list[Chunk]  # new, changed, or stored without a vector for the active model
    oversized: list[Chunk]


def make_plan(conn, config: IndexConfig) -> Plan:
    chunks = build_chunks(store.read_articles(conn), store.read_decisions(conn), config)
    changes = store.compare(chunks, store.read_chunks(conn))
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


def label(chunk: Chunk) -> str:
    """The first two lines of the header: source and reference, or event and penalty."""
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
        articles = sum(chunk.article_id is not None for chunk in chunks)
        print(
            f"{name}: {len(chunks):,} ({articles:,} of articles, "
            f"{len(chunks) - articles:,} of decisions)"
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


def _print_names(chunks: list[Chunk]) -> None:
    for chunk in chunks[:LISTED]:
        print(f"  - {label(chunk)}")
    if len(chunks) > LISTED:
        print(f"  - and {len(chunks) - LISTED:,} more")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.index.run")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build")
    parser.parse_args(argv)

    config = load_index_config()
    settings = Settings()
    settings.require("database_url")
    url = settings.database_url.get_secret_value()
    check_url(url, settings)
    with connect(url) as conn:
        conn.execute("set default_transaction_read_only = on")
        print_plan(make_plan(conn, config), config)
    print("Nothing was written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
