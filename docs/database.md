# Database

How the data of the project is stored, why the tables have this shape and who can read or write each one. The exact definition is in [`supabase/migrations`](../supabase/migrations); this document explains it.

The schema is applied to Supabase. The ingestion (E3 and E4) has filled the documents, decisions and regulations; the index build (E5) has filled `chunks` and `chunk_embeddings`. Migration `0009`, with the fixed-size chunks of the baselines, is part of spec 05 and is not applied yet.

![Database schema](../diagrams/database-schema.svg)

## The idea in one minute

The system answers questions from two kinds of documents, and each kind follows its own path:

- **Regulations change over time.** Each regulation has several issues per season. The text of an article is stored once for every range of issues in which it does not change.
- **Decisions can change later.** Each decision keeps its penalty, the cars it concerns and the articles it cites. A later document, such as a right of review, can amend or rescind it.

Both meet in two places: a decision cites the version of an article that was in force on the day of the event, and both are cut into chunks that can be searched.

There are 17 tables in four groups, plus `schema_migrations`, which records the migrations applied, and four views.

| Group | Tables | Migration |
| --- | --- | --- |
| Core | `events`, `source_documents`, `regulation_issues`, `articles`, `article_crosswalk` | `0001` |
| Decisions | `decisions`, `decision_cars`, `decision_citations`, `document_links` | `0002` |
| Retrieval | `chunks`, `chunk_embeddings`, `chunk_articles` | `0003`, `0009` |
| Operations | `ingestion_runs`, `answer_traces`, `feedback`, `showcase`, `app_settings` | `0004` |

The views are in `0005` and the access roles in `0006`. `0007` adds what the ingestion of decisions needs: `source_documents.parse_error` and the `reparse` mode of `ingestion_runs`. `0008` adds `decision_citations.resolution`. `0009` adds `chunks.issue_id` and `chunk_articles`.

## Core

| Table | One row per | What to know |
| --- | --- | --- |
| `events` | Grand Prix | The season and the name identify it |
| `source_documents` | version of an FIA file | Every other piece of data comes from one of these rows |
| `regulation_issues` | issue of a regulation | Says from which day to which day the issue applies |
| `articles` | text of an article | A new row only when the text changes |
| `article_crosswalk` | pair of equivalent articles | Connects the numbering before 2026 (`34.14 a)`) with the new one (`B1.6.2a`) |

**A document is identified by its URL and its hash.** If the FIA replaces a PDF, the URL is the same and the hash is new. The new file becomes a new row, and `superseded_by` of the old row points to it. Nothing is overwritten.

**A document that fails to parse is still stored**, with its text and the reason in `parse_error`. The `reparse` mode rebuilds it from the database once the parser is fixed, without downloading it again.

**A recalled document has no file.** The FIA sometimes withdraws a document. Its row stays, with `status = 'recalled'` and possibly no URL or hash, to explain the gap in the numbering.

**An article is identified by its code and its reference.** The number alone is not enough, because the F1 regulations and the International Sporting Code both have an Article 2.

### How an article is versioned

Suppose that an article keeps its text in issues 1 and 2 and changes in issue 3:

| `ref` | `text` | `valid_from_issue` | `valid_to_issue` |
| --- | --- | --- | --- |
| `33.3` | old text | issue 1 | issue 2 |
| `33.3` | new text | issue 3 | issue 3 |

When issue 4 arrives without changes, only `valid_to_issue` of the second row moves. The article keeps its id, its chunks and its embeddings, so nothing has to be computed again.

The dates are in `regulation_issues`. `effective_to` is the last day in force, included, and it is empty while the issue applies. The ingestion must therefore close an issue on the day before the next one starts. Issues are sorted by `effective_from` and not by `issue_no`, which is text such as `6 V2`.

## Decisions

| Table | One row per | What to know |
| --- | --- | --- |
| `decisions` | decision document | Facts, penalty and current outcome |
| `decision_cars` | car in a decision | A decision against a team has one row with only `competitor` |
| `decision_citations` | article cited by a decision | `article_id` is empty until the version in force is found |
| `document_links` | reference from one document to another | `to_doc_id` is empty until the cited document is loaded |

**Cars have their own table** because one document can concern many of them, for example when lap times are deleted. Counting `decisions` gives decisions, and counting `decision_cars` gives cars.

**The penalty is stored twice, on purpose.** `decision` keeps the original wording. `penalty_type` and `penalty_value` hold a normalised version that can be counted. The unit of the value depends on the type: seconds, grid places or euros.

**The outcome is stored apart from the penalty.** `outcome_status` is `in_force`, `amended` or `rescinded`. The last two require `outcome_doc_id`, the document that made the change. Admitting a review does not change the status: the penalty stands until the stewards decide.

**Links use the event and the number of the document**, because that is how the documents cite each other. This lets them be loaded in any order, and a review can concern a decision of another event.

| `relation` | The document that cites |
| --- | --- |
| `summons` | calls a competitor to the stewards |
| `decides` | resolves an earlier document, such as a summons |
| `admits_review` | accepts that a decision will be reviewed |
| `reviews` | gives the result of the review |
| `appeals` | appeals against a decision |

## Retrieval

| Table | One row per | What to know |
| --- | --- | --- |
| `chunks` | piece of searchable text | Comes from exactly one article, one decision or one regulation issue |
| `chunk_embeddings` | chunk and embedding model | Two models can live side by side and be compared |
| `chunk_articles` | article covered by a `fixed` chunk | Only for the chunks of a regulation issue |

`chunking` says how a chunk was cut: `structure` follows the articles, and `fixed` uses a fixed size and serves the naive RAG baseline. Each one takes its source from a different column:

| Chunk | Source | Articles it covers |
| --- | --- | --- |
| `structure`, article | `article_id` | That one |
| `fixed`, regulation | `issue_id` | Every one it overlaps, in `chunk_articles` |
| Both, decision | `decision_id` | None |

With `structure`:

| | Article version | Decision |
| --- | --- | --- |
| Chunks | One, or several if the text is over 2,000 characters. `chunk_index` gives the reading order | Always one |
| `text` | The stored text or a part of it, cut at the end of a sentence | `Fact` and `Reason`, or `Fact` and `Decision` when there is no `Reason` |
| `context_header` | Code, start date, reference, titles of the ancestors, own title and opening text of the parent | Event, season, session, penalty and outcome |

With `fixed`, the articles of an issue are joined in reading order, each with its reference and title, and the text is cut every 2,000 characters, at the last space before the limit. Decisions over that size are also cut, and `context_header` is empty. The chunks cross articles because half of the articles have under 182 characters: cutting inside them would only copy `structure`.

The header makes a `structure` chunk understandable on its own: "Disqualification from the results." says nothing without its parent. It has the start date of the version but not the end date, which moves with every new issue and would force the chunk to be rebuilt. To know whether an article is in force, filter by date in SQL.

**A changed chunk is deleted and inserted again**, never updated. Its embeddings go with it, so a vector always belongs to the text that is stored. `chunk_id` can therefore change, and citations use the id of the article or the decision instead.

There are two ways to search:

- **By words.** Postgres fills `tsv` from the header and the text, and a GIN index makes it fast.
- **By meaning.** An HNSW index compares vectors by cosine distance. It covers only `text-embedding-3-small`, with 1,536 dimensions. Another model needs its own index in a new migration.

A vector query uses the index only if it repeats both the model filter and the cast. Without them the result is the same, but the whole table is read:

```sql
select chunk_id
from chunk_embeddings
where model = 'text-embedding-3-small'
order by embedding::vector(1536) <=> $1
limit 10;
```

With the default settings the index can miss the nearest chunks without any error, so the searches also run `set local hnsw.ef_search = 400`. The measurements are in [the index report](e5_index.md).

Both ways of cutting share these tables, so every search also filters by `chunking`.

Deleting an article, a decision or an issue also deletes its chunks and their embeddings.

## Operations

| Table | One row per | What to know |
| --- | --- | --- |
| `ingestion_runs` | run of the pipeline | Counts new, changed and failed documents. `mode` is `backfill`, `incremental` or `reparse` |
| `answer_traces` | question answered | Steps, SQL, citations, tokens and latency. The API creates the id |
| `feedback` | vote on an answer | `rating` is -1 or 1, and the answer must have a trace |
| `showcase` | recorded answer | Shown while the live system is off |
| `app_settings` | setting | `llm_enabled` starts as `false`: no paid model call until it is turned on |

`showcase.trace_ref` is not a foreign key, so old traces can be deleted without losing the recorded answers.

## Views

The views join the tables into the form that the API and the agent need.

| View | Use |
| --- | --- |
| `v_decisions` | Count and filter decisions. Cars, drivers and teams come as arrays |
| `v_decision_citations` | Know which articles are applied, and how often |
| `v_articles` | Find the text of an article on a given date |
| `v_freshness` | Say how recent the data is. It always returns one row |

The two decision views leave out superseded and recalled documents. Two examples:

```sql
-- How many 5-second penalties of 2025 are still in force?
select count(*)
from v_decisions
where season = 2025
  and penalty_type = 'time_penalty'
  and penalty_value = 5
  and outcome_status = 'in_force';
```

```sql
-- What did article 33.3 say on 1 June 2025?
select text, url
from v_articles
where code = 'F1_SPORTING_REGULATIONS'
  and ref = '33.3'
  and in_force_from <= date '2025-06-01'
  and (in_force_to is null or in_force_to >= date '2025-06-01');
```

## Who can do what

| Who | Can do | Used by |
| --- | --- | --- |
| `postgres` | Everything | Migrations and ingestion |
| `rag_reader` | `SELECT` on the four views, `chunks`, `chunk_articles`, `chunk_embeddings`, `articles`, `app_settings` and `showcase` | API and the SQL written by the agent |
| `rag_writer` | `INSERT` on `answer_traces` and `feedback`, except the columns `reviewed` and `promoted_to_eval` | API |
| `anon`, `authenticated` | Nothing on these tables and views | Roles of the Supabase Data API, not used here |

The agent writes its own SQL, so the protection is in the database and not in the code:

- **No write privileges.** `rag_reader` cannot change any data, whatever SQL it receives.
- **Second layer.** Its queries are cancelled after 5 seconds and its transactions are read-only by default. A session can change both settings, so they are not the main protection.
- **Row Level Security on every table.** A new table is closed until a policy opens it.
- **`rag_writer` cannot read**, not even what it has just inserted.

## Changing the schema

1. Record the change in [`DECISIONS.md`](../DECISIONS.md) if it affects a contract.
2. Add a new file to `supabase/migrations`, such as `0007_name.sql`. An applied file is never edited: the runner compares hashes and stops.
3. Run the tests against the local database, then `uv run python -m scripts.db migrate`.
4. Update `TABLES` in `diagrams/make_schema.py`, run it, and review this document.

The commands are in the [README](../README.md#database).
