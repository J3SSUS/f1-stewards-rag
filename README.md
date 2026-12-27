# F1 Stewards RAG

A question-answering system over the official documents that govern Formula 1: the sporting regulations, the International Sporting Code and the stewards' decisions of every event since 2022. Every answer will cite the exact article version or decision it rests on, and the system will say so when the documents do not cover a question.

> **Status: early development.** The documents are loaded and indexed for search. The evaluation, the agent and the demo are not built yet.

![Architecture overview](diagrams/architecture-overview.svg)

## Why it is not a simple RAG

- **Rules change during the season.** Section B of the 2026 regulations has nine issues. An answer must use the version in force on the date of the event.
- **Article numbers changed in 2026.** The unsafe release rule was `34.14 a)` and is now `B1.6.2a`.
- **Decisions can be reversed.** A right of review can rescind a penalty weeks later, sometimes from another event.
- **Some questions are not searches.** "How many 5-second penalties were given for collisions in 2025?" needs SQL, not similarity.

## Planned approach

An agent built with LangGraph chooses between hybrid search, SQL, precedents and version comparison. It is measured against three simpler systems: long context, naive RAG and hybrid RAG. The main result will be a table of quality, cost and latency per type of question, showing where the agent is worth its cost and where it is not.

**Stack:** Python 3.12, Supabase (Postgres and `pgvector`), LangChain and LangGraph, FastAPI, MLflow.

## Progress

- [x] Project foundation and ingestion spike
- [x] Source checks: templates, article numbering, regulation PDFs and terms of use
- [x] Database schema and access roles
- [x] Ingestion of decisions and regulations
- [x] Index: chunks, embeddings and full-text search
- [ ] Baselines and evaluation sets
- [ ] Agent and tools
- [ ] API and public demo

One finding so far: the regulation PDFs keep repealed wording as struck-out text, and plain text extraction returns it as if it were in force. More in [the source checks](docs/e1_findings.md).

## Run it locally

The foundation, the database schema, the ingestion and the index run today. They need [uv](https://docs.astral.sh/uv/) and, for MLflow and the database tests, Docker.

```bash
uv sync
uv run pytest
docker compose up -d   # MLflow at http://localhost:5001
```

### Database

The schema lives in [`supabase/migrations`](supabase/migrations) and is applied with a small runner. Copy `.env.example` to `.env`, fill in the three database URLs of your Supabase project, and run:

```bash
uv run python -m scripts.db status          # applied and pending migrations
uv run python -m scripts.db migrate         # apply the pending ones
uv run python -m scripts.db set-passwords   # enable login for rag_reader and rag_writer
```

An applied migration is never edited: every change is a new file.

### Stewards' decisions

The decisions of 2022 to 2026 are loaded from fia.com into Supabase with one command. It reads the FIA event pages, downloads the stewards' PDFs it has not stored yet into `data/raw/` (never committed), and parses them. fia.com asks for 10 s between requests, so a season takes about two hours.

```bash
uv sync --group ingest
uv run python -m src.ingestion.run backfill --from 2025-01-01 --to 2025-12-31 [--event "Monaco Grand Prix"] [--dry-run]
uv run python -m src.ingestion.run reparse [--season 2025] [--event "Monaco Grand Prix"] [--failed-only]
```

`reparse` rebuilds the parse of stored documents after a parser fix, without calling fia.com. Each run writes a report in `data/reports/`. Figures and checks are in [the ingestion report](docs/e3_ingestion.md).

### Regulations

The Sporting Regulations of 2022 to 2025, Sections A and B of the 2026 F1 Regulations, the International Sporting Code (with parts of Appendices L and H) and the stewards' guidelines are split into articles, one row for each version of the text. Each citation of a decision is then linked to the version in force on the date of its event.

```bash
uv run python -m src.ingestion.run regulations [--code ISC] [--season 2026] [--dry-run]
```

`--dry-run` lists the issues and their dates in force without downloading a PDF. The PDFs are kept in `data/raw/regulations/` (never committed), so a second run downloads none. Figures, checks and known limits are in [the regulations report](docs/e4_regulations.md).

### Index

Every article version and decision becomes one or more chunks with a context header, embedded with `text-embedding-3-small`. Run it after `reparse` or `regulations`: it writes only what changed.

```bash
uv run python -m src.index.run build                    # what would change, and its cost
uv run python -m src.index.run build --yes              # write and embed (needs OPENAI_API_KEY)
uv run python -m src.index.run search "unsafe release" [--by text]
uv run python -m src.index.run sizes                    # against the 500 MB of the free plan
```

The whole corpus is 8,938 chunks and cost 0.02 USD. Figures, checks and test queries are in [the index report](docs/e5_index.md).

### Database tests

The database tests build the schema from scratch in a disposable Postgres, never in Supabase. Without it they are skipped.

```bash
docker compose --profile test up -d --wait db-test
uv run pytest
```

## Documentation

- [Scope and architecture](docs/definition_scope_architecture.md)
- [Database: diagram and explanation](docs/database.md)
- [Decision log](DECISIONS.md)
- [Source checks](docs/e1_findings.md)
- [Ingestion of decisions: figures and checks](docs/e3_ingestion.md)
- [Ingestion of regulations: figures and checks](docs/e4_regulations.md)
- [Index: figures, checks and test queries](docs/e5_index.md)
- [Evaluation metrics, explained](docs/metrics.md)

## Disclaimer

This is an unofficial, non-commercial portfolio project. It is not affiliated with or endorsed by the FIA, Formula 1 or any team. The regulations and decisions belong to the FIA; this repository does not contain them and links to the originals on [fia.com](https://www.fia.com). Answers are not official interpretations of the rules.
