# SPEC 04 — Chunks, embeddings and index

> **Status:** Approved
> **Depends on:** SPEC 01 (schema and roles), SPEC 02 (decision ingestion), SPEC 03 (regulations and citation resolution)
> **Backlog:** E5, tasks E5.1 to E5.6
> **Date:** 2026-12-24
> **Objective:** Turn every article version and every decision into chunks with a context header, embedded with `text-embedding-3-small` and searchable by vector and by full text, through a local command that can run twice without changing anything.

## Scope

**In:**

- **New modules in `src/index/`**
  - `chunker.py`: cuts an article version or a decision into `structure` chunks. An article over 2,000 characters is split between paragraphs, list items or definitions, never mid-sentence. A decision is always one chunk.
  - `headers.py`: the context header of each chunk.
    - Articles: code, start date, reference, titles of the ancestors, own title and opening text of the parent.
    - Decisions: event, season, session, penalty and final outcome.
  - `embedder.py`: calls the embeddings API in batches, with retries, and counts tokens and cost.
  - `store.py`: compares the computed chunks with the stored ones, and writes only the differences.
  - `run.py`: the commands `build`, `search` and `sizes`.
- **`build`**: writes the chunks and embeds those without a vector for the active model. Without `--yes` it writes nothing and calls no API: it prints the chunks to add, change and delete, with the estimated tokens and cost. `--limit` embeds only the first chunks, for the pilot.
- **`search`**: a manual query, by vector or by full text, that connects as `rag_reader`.
- **`sizes`**: the size of each table and index against the 500 MB limit.
- `config/index.json`: active model, its dimensions and price, batch size, and size limits of chunks and headers.
- `openai` in the dependency group `ingest`.
- The full load against Supabase.
- `docs/e5_index.md`: figures of the load, the embedding shortlist, the space check with its projections, and the 10 smoke queries.
- The architecture document, `docs/database.md` and `BACKLOG.md` in line with the decisions of 2026-12-24.

**Out of scope (for future specs):**

- Fixed-size chunks (`chunking = 'fixed'`), LangChain retrievers and any retrieval metric (E6).
- Fusion of both searches, the version-in-force filter, the reranker, and loading `voyage-4` or `Qwen3-Embedding-0.6B` (E7).
- The evaluation snapshot (E2.8). This spec only measures whether it fits.
- Rebuilding chunks automatically when a decision or a regulation changes (E13). Here `build` is run by hand.
- Query embeddings from the API and their `llm_enabled` check (E14).
- Calls to a generative model.

## Data model

No migration. `chunks` and `chunk_embeddings` (migration `0003`) are filled for the first time, with `chunking = 'structure'`.

**`chunks`**

| Column | Article | Decision |
| --- | --- | --- |
| `article_id`, `decision_id` | the article version | the decision, only if it is in `v_decisions` |
| `chunk_index` | from 0, in reading order | always 0 |
| `context_header` | see below; the same in every chunk of the article | see below |
| `text` | the stored text, or a part of it | `Fact`, `Reason`, and `Decision` when there is no `Reason`, one per line |

Header of an article:

```
F1 Regulations, Section B, in force from 2026-02-27
B1.9.5i
ORGANISATION OF A COMPETITION > Incidents, Infringements & Penalties > Penalties for Incident(s) during a TTCS
In the event of an incident during any TTCS, the stewards may impose any one of the penalties below on any driver involved in an Incident:
```

Header of a decision:

```
Stewards' decision, Austrian Grand Prix 2023, Race
Penalty: 5 second time penalty
Outcome: in force
```

- Ancestors and parent are the versions in force on the date the article version started.
- The last line of an article header is the text of its parent, cut at a word to 200 characters. It is left out when the parent only has a title, or there is no parent.
- A line or part without data is left out. 98 decisions have no session.
- The penalty line is written from `penalty_type`, `penalty_value`, `penalty_points` and `penalty_suspended`, not copied from `Decision`.
- Cars, drivers and cited articles are not in the header: they are filters.
- An article of up to 2,000 characters is one chunk. A longer one is cut only after a line that ends in `.` or `;`, as close to the limit as possible. Joining its chunks gives back the stored text.
- If no such line comes before the limit, the chunk runs to the next one and the report names it.

**`chunk_embeddings`**: one row per chunk, `model = 'text-embedding-3-small'`. The embedded text is `context_header`, a line break and `text`.

**Changes.** `build` computes every chunk and compares `context_header` and `text` with the stored ones:

| Chunk | Action |
| --- | --- |
| Same | nothing |
| New | insert |
| Different | delete and insert, so its old embedding goes with it |
| Its source no longer gives it | delete |

Then it embeds every chunk without a vector for the active model. A vector therefore always matches the text of its chunk, and a build that stops halfway continues where it was.

**`config/index.json`**

```json
{
  "embedding": {
    "model": "text-embedding-3-small",
    "dimensions": 1536,
    "usd_per_million_tokens": 0.02,
    "batch_size": 128
  },
  "max_article_chars": 2000,
  "max_parent_chars": 200
}
```

## Implementation plan

Each step ends with the tests passing and can be committed on its own.

1. **Update the project documents.** With the `DECISIONS.md` lines already recorded, bring the architecture document, `docs/database.md` and E5 of `BACKLOG.md` in line with them.
2. **Configuration.** `config/index.json` and its pydantic model.
   - Tests: the file loads, and a typo in a key fails.
3. **Splitting.** The part of `chunker.py` that cuts long articles.
   - Tests: 2,000 characters give one chunk, no chunk ends mid-sentence, joining the chunks gives back the text, and a text with no place to cut is reported.
4. **Article headers.** `headers.py` for the four codes.
   - Tests: ancestors and parent are those of the start date, a later change of the parent changes nothing, the parent text is cut at a word, and an article without a parent works.
5. **Decision headers and text.** One test per `penalty_type`, plus: suspended penalty, penalty points, rescinded outcome, no session, no `Reason`, and neither `Fact` nor `Reason`.
6. **Store.** `store.py` compares and writes the differences.
   - Database tests: a second run changes nothing, a new outcome replaces only the chunk of that decision and its vector, and a superseded decision loses its chunk.
7. **`build` without `--yes`.** Prints chunks to add, change and delete, with estimated tokens and cost. Writes nothing and calls no API.
   - Check against Supabase: read 20 chunks by hand, including Article 20 of the Code.
8. **Embedder.** Adds `openai`. Batches, retries on rate limits and server errors, and a commit per batch.
   - Tests with a fake client: the order of the vectors is kept, a wrong dimension fails, and a build stopped halfway embeds only what is missing.
9. **`build --yes`.** Joins the store and the embedder, refuses the URLs of `rag_reader` and `rag_writer`, and saves a report in `data/reports/`.
10. **`search` and `sizes`.** `search` connects as `rag_reader`, by vector (using the partial HNSW index) or by full text.
    - Database tests: both find a known chunk, and `explain` shows the index in use.
11. **Pilot load.** Needs `OPENAI_API_KEY` in `.env`. An option `--limit 100` embeds 100 chunks; check the real tokens and cost against the estimate.
12. **Full load.** `build --yes` over the whole corpus, then a second run that changes nothing.
13. **Space check.** `sizes` before and after, with the projection of a second embedding set, of `halfvec` and of the snapshot. Says whether E2.8 fits.
14. **Smoke queries.** 10 queries by both searches, "unsafe release" among them, plus `ts_debug` on `B1.6.2a` and its exact `(code, ref)` match.
15. **Close.** `docs/e5_index.md`, the commands and progress in `README.md`, and E5.1 to E5.6 in `BACKLOG.md`.

## Acceptance criteria

**Chunks**

- [ ] Every row of `articles` has at least one `structure` chunk, and every row of `v_decisions` has exactly one.
- [ ] No chunk belongs to a decision whose document is recalled or superseded.
- [ ] For every article, joining its chunks in order gives back the stored text.
- [ ] No article chunk is over 2,000 characters, except those the report names, and each of them is explained in `docs/e5_index.md`.
- [ ] Every chunk of a divided article, except the last, ends in `.` or `;`.
- [ ] Every article header has its reference and start date, and none has an end date or an issue range.
- [ ] The headers of `B1.9.5i` (from 2026-02-27) and of the unsafe release of car 31 (Austria 2023) are the ones in the data model.
- [ ] The header of every decision that is not `in_force` names its outcome.
- [ ] 20 chunks were read by hand against their source: 10 articles, among them one part of Article 20 of the Code, and 10 decisions. Every problem found is fixed or recorded.

**Embeddings**

- [ ] Every chunk has exactly one vector with `model = 'text-embedding-3-small'`, of 1,536 dimensions.
- [ ] `docs/e5_index.md` has the real tokens and cost of the full load next to the estimate.

**Repeating and resuming**

- [ ] `build` without `--yes` writes no row and calls no API.
- [ ] A second `build --yes` adds, changes and deletes nothing, and calls no API.
- [ ] A build stopped halfway and run again embeds only the chunks that had no vector (test with a fake client).
- [ ] Changing the outcome of a decision replaces its chunk and its vector, and no other (database test).

**Search**

- [ ] For "unsafe release", at least 4 of the first 5 results of each search are about an unsafe release.
- [ ] `docs/e5_index.md` has the 10 smoke queries with the first 5 results of both searches, and a comment on each bad result.
- [ ] `explain` shows that the vector search uses `chunk_embeddings_text_embedding_3_small_idx`, and the full-text search `chunks_tsv_idx`.
- [ ] `docs/e5_index.md` shows how `ts_debug` splits `B1.6.2a`, and an exact match by `(code, ref)` returns its chunks.
- [ ] `search` works with the URL of `rag_reader`.

**Space**

- [ ] `docs/e5_index.md` has the size of every table and index, and the projections of a second embedding set, of `halfvec` and of the snapshot.
- [ ] It states whether the snapshot of E2.8 fits in the 500 MB, or the fallback applies.

**Safety**

- [ ] `build` refuses the URLs of `rag_reader` and `rag_writer`.
- [ ] No test touches the network, and without Docker or `OPENAI_API_KEY` `uv run pytest` passes with the database tests skipped.
- [ ] No key and no text of an FIA document is committed outside the short quotes of `docs/e5_index.md`.

## Decisions

**Scope**

- **Yes:** one spec for all of E5. It closes with one result: the whole corpus indexed and searchable. **No:** a separate spec for the embedding shortlist, which is only a documented choice here.
- **No:** fixed-size chunks and retrievers. They belong to the systems that E6 and E7 measure.
- **No:** loading the other two candidates now. Without the evaluation sets there is nothing to compare them with.

**Chunks**

- **Yes:** one chunk per article version, also when it is only a title. Six of those titles are cited in decisions, and a cited article must be findable. **No:** leaving them out as noise; E6 can measure that.
- **Yes:** a limit of 2,000 characters. It divides 32 of the 6,994 versions and keeps few topics in each chunk. **No:** 4,000, which mixes more definitions in one vector.
- **No:** joining short sub-articles into one chunk. A citation points to one article, and a joined chunk would point to several.
- **No:** overlap between the chunks of an article. The cuts fall at the end of a sentence, and the header already gives the context.
- **Yes:** one chunk per decision, whatever its length. The longest has 3,892 characters of `Fact` and `Reason`, well under the limit of the model.
- **Yes:** `Decision` in the text only when there is no `Reason`. **No:** always, because the header already states the penalty.

**Headers**

- **Yes:** the start date. **No:** the issue range, which changes with every issue and would rebuild chunks whose article did not change.
- **Yes:** the opening text of the parent. Without it, "Disqualification from the results." has no meaning. **No:** a header written by an LLM: it costs more, and two runs can give different texts.
- **Yes:** ancestors as they were when the version started. **No:** the current ones, because a change in a title would rebuild every chunk below it.
- **No:** cars, drivers and cited articles. They are filters, and the cited articles would give away the answer of the precedent set of E6.

**Build**

- **Yes:** comparing the text and header with the stored ones. **No:** a hash column, which needs a migration to save a comparison that takes seconds.
- **Yes:** deleting and inserting a changed chunk. Its old vector goes with it, so a vector never belongs to another text. **No:** updating it in place. Citations do not depend on `chunk_id`.
- **Yes:** showing the cost by default and writing only with `--yes`. **No:** checking `llm_enabled`, which protects the public demo and not a local command.
- **Yes:** the synchronous API. **No:** the batch API, which is cheaper but saves about one cent and can take hours.

**Embedding models**

- **Yes:** `text-embedding-3-small` first, as decided on 2026-12-13.
- **Yes:** `voyage-4` and `Qwen3-Embedding-0.6B` as candidates: another provider and an open model. **No:** `text-embedding-3-large`, whose 3,072 dimensions do not fit a normal HNSW index.
- **No:** a Claude model. Anthropic does not offer embeddings.

## Risks

| Risk | Mitigation |
| --- | --- |
| Hundreds of very short or title-only chunks crowd the results | The header gives them context; the smoke queries show it early, and E6 measures it |
| The same article in several versions fills the first results with near copies | Expected until the version filter of E7.2; the smoke queries note it and do not count it as a bad result |
| Most of a short chunk is its header, so sub-articles of one parent get similar vectors | The parent text is limited to 200 characters in `config/index.json`; E6 can compare another value |
| A line inside a sentence ends in `.` (`Art.`, `No.`) and the text is cut there | The splitter ignores known abbreviations; the divided articles are few enough to read them all |
| The vectors and their index take much more than the text (about 125 MB estimated for one set) | The space check measures it after the load; `halfvec` or deleting a set are the ways out |
| The connection to Supabase or the API fails halfway | One commit per batch; the next `build` embeds only what is missing |
| `reparse` or `regulations` runs and nobody runs `build` | `build` without `--yes` shows what is out of date; `README.md` names it as the step after both; E13 makes it automatic |
| OpenAI changes or withdraws the model | The model is stored with every vector, and another one is loaded next to it without deleting the first |
| A paid call by mistake | Nothing is sent without `--yes`, and the whole corpus costs about 0.02 USD |

## What is **not** in this spec

- Fixed-size chunks, LangChain retrievers and retrieval metrics (E6).
- Fusion, version filter, reranker, and the other two embedding models (E7).
- The evaluation snapshot (E2.8).
- Automatic rebuilding of chunks (E13).
- Query embeddings from the API and their `llm_enabled` check (E14).
- Calls to a generative model.

Each one of those goes in its own spec.
