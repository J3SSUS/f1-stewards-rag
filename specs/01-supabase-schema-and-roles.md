# SPEC 01 — Supabase schema and access roles

> **Status:** Implemented
> **Depends on:** None
> **Backlog:** E2, tasks E2.1 to E2.7 (E2.8 waits for the space check in E5.5)
> **Date:** 2026-12-13
> **Objective:** Create the whole data model and its two restricted access roles in Supabase from versioned migrations that can rebuild the database from scratch.

## Scope

**In:**

- Six SQL migrations in `supabase/migrations/`:
  - `0001_core.sql`: `pgvector`, `events`, `source_documents`, `regulation_issues`, `articles`, `article_crosswalk`.
  - `0002_decisions.sql`: `decisions`, `decision_cars`, `decision_citations`, `document_links`.
  - `0003_retrieval.sql`: `chunks`, `chunk_embeddings`, the full-text index and the HNSW index for `text-embedding-3-small` (1,536 dimensions).
  - `0004_operations.sql`: `ingestion_runs`, `answer_traces`, `feedback`, `showcase`, `app_settings` with `llm_enabled = false`.
  - `0005_views.sql`: `v_decisions`, `v_decision_citations`, `v_articles`, `v_freshness`.
  - `0006_roles.sql`: `rag_reader` and `rag_writer` without login, their grants, the RLS policies and the 5-second statement timeout of `rag_reader`.
- `scripts/db.py`, built on `psycopg`, with three commands:
  - `migrate` applies the pending migrations in order, each in one transaction, and records them.
  - `status` lists applied and pending migrations.
  - `set-passwords` enables login for both roles with the passwords found in `.env`.
- A disposable Postgres 17 with `pgvector` in `docker-compose.yml`, used only by tests.
- Tests that build the schema from scratch and check the constraints, the views and the permissions of both roles.
- The migrations applied to the Supabase project, with a read-only check of the result.
- The contract changes recorded in `DECISIONS.md` and in the architecture document.

**Out of scope (for future specs):**

- `eval_snapshot` (E2.8), until E5.5 measures the space.
- Loading any real data: events, documents, articles or embeddings (E3 to E5).
- Parsers, and the logic that computes `outcome_status` or resolves the version in force. This spec only creates where the results are stored.
- Calls to the OpenAI API.
- Indexes for other embedding models: each one gets its own migration.
- The retrieval queries, including `hnsw.iterative_scan` (E5 and E7).
- Running the database tests in GitHub Actions (E12).
- Automatic rollback: an error is fixed with a new migration.
- The Supabase MCP connection, which is a development tool.

## Data model

All tables live in `public` with Row Level Security on. Unless noted, ids are `bigint generated always as identity`. Fixed lists of values are `text` with a `check`. `?` marks a nullable column.

### 0001 Core

```
events(event_id, season, round?, name, event_date?)
    unique (season, name)

source_documents(doc_id, event_id?, kind, status, title, doc_number?, url?, sha256?,
                 published_at?, fetched_at?, raw_text?, norm_text?, superseded_by?)
    kind:   decision | summons | right_of_review | protest | regulation | guidelines | other | unknown
    status: published | recalled
    unique (url, sha256); only a recalled document may lack url and sha256

regulation_issues(issue_id, doc_id, code, section?, season, issue_no, effective_from, effective_to?)
    code: F1_REGULATIONS | F1_SPORTING_REGULATIONS | ISC | GUIDELINES
    issue_no is text ("09", "6 V2"); order comes from effective_from
    unique nulls not distinct (code, section, season, issue_no)

articles(article_id, code, ref, title?, text, text_sha256, parent_ref?,
         valid_from_issue, valid_to_issue)
    unique (code, ref, valid_from_issue)

article_crosswalk(old_article_id, new_article_id, relation, confidence, validated_by?)
    relation: same | modified | split | merged
```

### 0002 Decisions

```
decisions(decision_id, doc_id, event_id, doc_number, session?, incident_time?, fact?, infringement?,
          decision, reason?, penalty_type, penalty_value?, penalty_points?, penalty_suspended,
          outcome_status, outcome_doc_id?)
    unique (doc_id)
    penalty_type: time_penalty | drive_through | stop_and_go | grid_drop | pit_lane_start | fine |
                  reprimand | warning | disqualification | lap_time_deleted | no_further_action | other
    penalty_value: seconds, grid places or euros, according to penalty_type
    outcome_status: in_force (default) | amended | rescinded; the last two require outcome_doc_id

decision_cars(decision_car_id, decision_id, car?, driver?, competitor?)
    one row per car; a decision against a team has only competitor
    unique nulls not distinct (decision_id, car, competitor)

decision_citations(decision_id, code, ref, article_id?)
    primary key (decision_id, code, ref); article_id is empty until the citation is resolved

document_links(link_id, from_doc_id, relation, to_event_id, to_doc_number, to_doc_id?)
    relation: summons | decides | admits_review | reviews | appeals
    from the document that cites to the cited one; to_doc_id is empty until that document is loaded
    unique (from_doc_id, relation, to_event_id, to_doc_number)
```

### 0003 Retrieval

```
chunks(chunk_id, article_id?, decision_id?, chunking, chunk_index, context_header, text, tsv)
    exactly one of article_id and decision_id; deleted together with its source
    chunking: structure | fixed
    tsv: generated from context_header and text, English configuration, GIN index

chunk_embeddings(chunk_id, model, embedding vector)
    primary key (chunk_id, model)
    text-embedding-3-small rows must have 1,536 dimensions
    partial HNSW index, cosine distance, on embedding::vector(1536)
        where model = 'text-embedding-3-small'
```

### 0004 Operations

```
ingestion_runs(run_id, mode, window_from, window_to, started_at, finished_at?, new_docs,
               changed_docs, failed_docs, status)
    mode: backfill | incremental; status: running | succeeded | failed

answer_traces(trace_id uuid, question, rewritten_question?, steps jsonb, sql?, citations jsonb,
              tokens?, latency_ms?, created_at)
    trace_id is generated by the API

feedback(feedback_id, trace_id, question, rating, comment?, created_at, reviewed, promoted_to_eval)
    rating: -1 | 1; comment up to 2,000 characters

showcase(showcase_id, question, answer, citations jsonb, trace_ref?, recorded_at)

app_settings(key, value jsonb, updated_at)
    first row: llm_enabled = false
```

### 0005 Views

| View | One row per | Content |
| --- | --- | --- |
| `v_decisions` | decision | Event, season, document number and URL, `cars`, `drivers` and `competitors` as arrays, facts, penalty, outcome and the URL of the document that changed it |
| `v_decision_citations` | decision and cited article | Season, event, code, reference and `article_id` |
| `v_articles` | article version | Code, reference, title, text, `in_force_from`, `in_force_to` and the URL of the issue |
| `v_freshness` | whole database (one row) | Newest document (event, number, publication date) and date of the last successful run |

`v_decisions` and `v_decision_citations` leave out superseded and recalled documents.

### 0006 Roles

| Role | Can do | Limits |
| --- | --- | --- |
| `rag_reader` | `SELECT` on the four views, `chunks`, `chunk_embeddings`, `articles`, `app_settings`, `showcase` | 5-second statement timeout, read-only transactions by default |
| `rag_writer` | `INSERT` on `answer_traces`, and on `feedback` except `reviewed` and `promoted_to_eval` | No `SELECT`, not even on what it inserts |

The views run with their owner's permissions, so `rag_reader` reads them without access to the tables behind them.

`schema_migrations(filename, sha256, applied_at)` is created by `scripts/db.py` and records what was applied.

## Implementation plan

Each step ends with the tests passing and can be committed on its own.

1. **Record the contract changes.** Add to `DECISIONS.md`: `v_articles` and `v_freshness` join the list of `rag_reader`; `decision_cars` replaces the car columns of `decisions`; `chunks` points to its source with real foreign keys; `text-embedding-3-small` is the first embedding model, still subject to evaluation. Update the contracts and the data model in `docs/definition_scope_architecture.md`.
2. **Test database.** Add the service `db-test` (Postgres 17 with `pgvector`) to `docker-compose.yml`, under the profile `test`, on `127.0.0.1:5433` and without a volume. Check: it starts and `pgvector` is 0.8.0 or later.
3. **Migration runner.** Create `scripts/db.py` with `migrate` and `status`, and `tests/db/conftest.py` with a fixture that creates an empty database and drops it at the end. The fixture only accepts `127.0.0.1:5433` and skips the tests if it does not answer. Tests: migrations apply in order, a second run does nothing, a failing migration leaves no trace, and an applied file that was edited later is an error.
4. **`0001_core.sql`.** Tests: a published document needs `url` and `sha256`, a recalled one does not, and the same `(url, sha256)` cannot be inserted twice.
5. **`0002_decisions.sql`.** Tests: `rescinded` requires `outcome_doc_id`, a link can point to a document that is not loaded yet, and a decision accepts several cars.
6. **`0003_retrieval.sql`.** Tests with made-up vectors: wrong dimensions are rejected, deleting an article deletes its chunks and embeddings, full-text search finds a chunk, and `explain` shows that a vector query can use the HNSW index.
7. **`0004_operations.sql`.** Tests: `llm_enabled` starts as `false` and `rating` only accepts -1 and 1.
8. **`0005_views.sql`.** Tests with a small example: a rescinded decision shows its outcome and the URL of the document that changed it, superseded and recalled documents are left out, and `v_articles` returns one version for a given date.
9. **`0006_roles.sql` and `set-passwords`.** The command reads the passwords from `RAG_READER_DATABASE_URL` and `RAG_WRITER_DATABASE_URL` and never prints them. Tests connect as each role and check every permission, allowed and denied, and the 5-second limit.
10. **Apply to Supabase.** The user fills in the two role URLs in `.env`. Run `status`, `migrate` and `set-passwords`, then a read-only check: tables, indexes, views, RLS and one connection per role.
11. **Close.** Add the commands to `README.md`, update `.env.example`, and mark E2.1 to E2.7 in `BACKLOG.md`.

## Acceptance criteria

**Schema**

- [ ] On an empty database, `migrate` applies the six migrations and creates the 16 tables of the data model, the four views and both roles.
- [ ] A second `migrate` applies nothing and exits without error.
- [ ] If a migration fails, none of its changes remain and it is not recorded.
- [ ] If an applied file was edited, `migrate` stops and names the file.
- [ ] Row Level Security is on in every table of `public`.
- [ ] `app_settings` has one row, `llm_enabled = false`, and every other table of the data model is empty.

**Data rules**

- [ ] A published document without `url` or `sha256` is rejected; a recalled one is accepted.
- [ ] A decision with `outcome_status = 'rescinded'` and no `outcome_doc_id` is rejected.
- [ ] A link to a document that is not loaded is accepted with an empty `to_doc_id`.
- [ ] An embedding of `text-embedding-3-small` without exactly 1,536 dimensions is rejected.
- [ ] Deleting an article also deletes its chunks and their embeddings.
- [ ] `v_decisions` leaves out superseded and recalled documents.
- [ ] `v_articles` returns exactly one version of an article for a date inside its validity.

**Roles**

- [ ] `rag_reader` can read its nine objects: the four views, `chunks`, `chunk_embeddings`, `articles`, `app_settings` and `showcase`.
- [ ] `rag_reader` gets a permission error when it reads any other table, and on `INSERT`, `UPDATE`, `DELETE`, `CREATE` and `DROP`, even after turning off read-only transactions.
- [ ] A query of `rag_reader` that takes more than 5 seconds is cancelled.
- [ ] `rag_writer` can insert into `answer_traces` and `feedback`.
- [ ] `rag_writer` gets a permission error when it sets `reviewed` or `promoted_to_eval`, on any `SELECT`, `UPDATE` or `DELETE`, and when it inserts into any other table.

**Safety**

- [ ] The database tests refuse to run against any address other than `127.0.0.1:5433`.
- [ ] Without Docker, `uv run pytest` passes and reports the database tests as skipped.
- [ ] No password appears in the repository or in the output of `scripts/db.py`.

**Supabase**

- [ ] `status` shows the six migrations applied and none pending.
- [ ] `rag_reader` and `rag_writer` connect with the URLs in `.env`.
- [ ] The roles `anon` and `authenticated` have no privileges on the tables and views of `public`.

## Decisions

**Tools**

- **Yes:** our own migration runner with `psycopg`. No new tool to install, and the same command works locally, against Supabase and in CI.
- **No:** Supabase CLI. Standard, but one more dependency for six SQL files.
- **No:** changes made from the dashboard or through MCP. The repository would stop describing the real database.
- **Yes:** tests on a disposable Postgres in Docker. Building from scratch can be tested without risking real data.
- **No:** automatic rollback. A mistake is fixed with a new migration, so the history stays linear.

**Data**

- **Yes:** one row per decision plus `decision_cars`. Counting decisions and counting cars both give correct numbers.
- **No:** one row of `decisions` per car. A document of deleted lap times would inflate every count.
- **Yes:** an admitted review leaves the decision `in_force` and is stored as an `admits_review` link. The penalty stands until the stewards decide.
- **No:** a fourth status `under_review`. It mixes "is the penalty valid" with "is someone disputing it".
- **Yes:** recalled documents are stored without a file. They explain gaps in the numbering.
- **Yes:** links keep event and document number, and `to_doc_id` is filled in later. Documents can be loaded in any order, and a review can concern another event.
- **Yes:** `chunks` uses `article_id` and `decision_id` with foreign keys. **No:** a generic `source_id`, which the database cannot check.
- **Yes:** `penalty_type` stores the main penalty and `decision` keeps the full text. **No:** a table of penalties, until real data shows that it is needed.

**Embeddings**

- **Yes:** `text-embedding-3-small` (1,536 dimensions) as the first model. It is cheap, needs half the space of the large one and fits a normal HNSW index. The final choice is still made by evaluation (E7.4).
- **No:** `text-embedding-3-large` for now. Its 3,072 dimensions need `halfvec` to be indexed.
- **Yes:** an `embedding` column without a fixed dimension and one partial index per model. A second model is new rows and one migration.

**Access**

- **Yes:** `v_articles` and `v_freshness`. The API needs dates and links, not the internal tables.
- **No:** direct access to `source_documents`, `regulation_issues` and `ingestion_runs`.
- **Yes:** roles are created without login, and `set-passwords` takes the passwords from `.env`. The repository is public.
- **Yes:** write protection comes from missing privileges. Read-only transactions and the timeout are a second layer, because a session can change them.
- **Yes:** Supabase Data API off. The project connects directly to Postgres.

## Risks

| Risk | Mitigation |
| --- | --- |
| Local Postgres and Supabase differ (roles `anon` and `authenticated`, `pgvector` in the schema `extensions`, `postgres` is not a superuser) | Migrations create what is missing only when it does not exist, and never need a superuser. Step 10 checks the result in Supabase |
| A migration fails halfway in Supabase | One transaction per file: nothing of that file remains. Earlier files stay applied, and `migrate` resumes from the failed one |
| The session of `rag_reader` changes its own timeout or read-only mode | Writing stays impossible because the role lacks the privileges. The SQL tool of E10 must accept a single `SELECT` and set the timeout itself |
| A new table is left open by mistake | A test fails if any table of `public` has no Row Level Security, or if `rag_reader` can read something outside its list |
| The pooler does not accept the new roles at once, or needs another user format | Step 10 connects with each role before closing. The expected user is `<role>.<project-ref>` |
| Real documents do not fit the fixed lists (`kind`, `penalty_type`) | `unknown` and `other` exist, so nothing is lost. A new value is a short migration |
| The space of the HNSW index is larger than expected on the 500 MB plan | E5.5 measures it before a second model or the snapshot is added |

## What is **not** in this spec

- Real data of any kind, including embeddings.
- Calls to OpenAI.
- Parsers, outcome logic and version resolution.
- Retrieval queries and the SQL tool of the agent.
- `eval_snapshot` (E2.8).
- Database tests in GitHub Actions.

Each one of those goes in its own spec.
