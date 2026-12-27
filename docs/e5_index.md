# E5 index — figures and checks

Every article version and every decision is in Supabase as chunks with a context header, embedded with `text-embedding-3-small` and searchable by vector and by full text. They were loaded with `src.index.run build` (spec 04) on 2026-12-24.

## Commands

```bash
# What would change, with the estimated tokens and cost. Writes nothing and calls no API.
uv run python -m src.index.run build
# Write the differences and embed what has no vector. Continues where a failed run stopped.
uv run python -m src.index.run build --yes [--limit 100]
# A manual query, by vector (default) or by full text, as rag_reader.
uv run python -m src.index.run search "unsafe release" [--by text] [--limit 5]
# The size of every table and index.
uv run python -m src.index.run sizes
```

Run `build` after every `reparse` or `regulations`: nothing does it automatically until E13. Each `build --yes` writes `data/reports/index-<date and time>.json`, which is not committed.

## The load

| | Articles | Decisions | Total |
|---|---:|---:|---:|
| Sources | 6,994 | 1,847 | 8,841 |
| Chunks | 7,091 | 1,847 | 8,938 |

32 article versions are over 2,000 characters and were divided into 129 chunks. **No chunk is over the limit**, so there is no exception to explain.

| | Chunks | Estimated tokens | Real tokens | Estimated USD | Real USD |
|---|---:|---:|---:|---:|---:|
| Pilot (`--limit 100`) | 100 | 9,150 | 9,475 | 0.0002 | 0.0002 |
| Rest | 8,838 | 1,132,565 | 1,101,656 | 0.0227 | 0.0220 |
| **Total** | **8,938** | **1,141,715** | **1,111,131** | **0.0228** | **0.0222** |

The estimate counts 4 characters per token and was 2.7 % too high. The rest took 2 min 16 s. A second `build --yes` added, changed and deleted nothing, and called no API.

## Embedding shortlist

For the comparison of E7.4. The criteria are in `DECISIONS.md` (2026-12-24).

| | `text-embedding-3-small` | `voyage-4` | `Qwen3-Embedding-0.6B` |
|---|---|---|---|
| Provider | OpenAI, API | Voyage AI, API | Open model |
| Dimensions | 1,536 | 1,024 (also 256, 512, 2,048) | 1,024 (or fewer) |
| Longest input | about 8,000 tokens | 32,000 tokens | 32,000 tokens |
| USD per million tokens | 0.02 | 0.06 ¹ | depends on the host |
| Whole corpus | 0.022 USD (real) | about 0.07 USD | – |
| Memory to serve it | none, API | none, API | about 1.2 GB in 16 bits ² |
| Space of one set | 141 MB | about 118 MB | about 118 MB |

¹ Price of a reseller (OpenRouter); to check against Voyage before E7.4. ² 0.6 billion parameters of 2 bytes: more than a free host usually gives, so the demo would need one that serves it.

Sources, read on 2026-12-24: [OpenAI](https://developers.openai.com/api/docs/models/text-embedding-3-small), [Voyage in the MongoDB documentation](https://www.mongodb.com/docs/voyageai/models/text-embeddings/), [OpenRouter](https://openrouter.ai/voyageai/voyage-4/api), [Qwen model card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B).

## Checks

Automatic, over everything stored in Supabase:

- Every article version has at least one chunk and every decision of `v_decisions` exactly one. No chunk belongs to a recalled or superseded document.
- Joining the chunks of each article gives back its stored text. Every chunk of a divided article, except the last, ends in `.` or `;`.
- Every article header has its reference and its start date, and no end date or issue. Every decision header names its outcome (6 are not `in_force`).
- Every chunk has one vector of 1,536 dimensions. Ten chunks embedded again gave the same vector.

**Read against the source.** Claude compared 20 chunks with the text of their PDF: 10 articles, among them one part of Article 20 of the Code, and 10 decisions. 19 are right. The other one, `B1.2.1a`, has a problem of the parser (see the known limits). The five decisions of type `other` that have a `Reason` were read too: their text names the penalty, so leaving `Decision` out loses nothing.

## The HNSW index needs a wider search

With the default of pgvector (`hnsw.ef_search = 40`) the index missed results without any error: all of the 10 nearest chunks of "track limits lap time deleted" and 7 of 10 of "impeding another driver in qualifying". The vectors were right; an exact search found them.

| `ef_search` | Agreement with the exact search, 10 results | Worst question | Time in the server |
|---:|---:|---:|---:|
| 40 | 81 % | 0 of 10 | 1.5 ms |
| 100 | 98 % | 8 of 10 | 1.6 ms |
| 200 | 98 % | 8 of 10 | 2.0 ms |
| **400** | **99 %** | **9 of 10** | **4.0 ms** |
| 800 | 99 % | 9 of 10 | 106 ms: Postgres no longer uses the index |

Over the 10 smoke queries. The last 1 % is also there without the index, so it is probably a tie. The searches now set 400 (`DECISIONS.md`, 2026-12-24), and the retrievers of E6 and E7 must do the same. 100 stored vectors used as queries gave 100 % even with 40: **only real questions show this problem**, because their vectors are far from those of the chunks.

## Smoke queries

First 5 results of each search, on 2026-12-24. A date after an article is the start of that version. The same article in several versions is expected until the version filter (E7.2) and does not count as a bad result.

**1. unsafe release**

| | By vector | By full text |
|---:|---|---|
| 1 | Singapore GP 2025, Practice 2: 10,000 euro fine | Bahrain GP 2026, Race: 30,000 euro fine, suspended in full or in part |
| 2 | Las Vegas GP 2026, Qualifying: 5,000 euro fine | Guidelines, 2025-05-14: Unsafe release from a pit stop |
| 3 | Austrian GP 2024, Race: no further action | Guidelines, 2026-03-06: Unsafe release from a pit stop |
| 4 | British GP 2026, Qualifying: 5,000 euro fine | Guidelines, 2025-05-14: Unsafe release from a pit stop where the driver is at fault |
| 5 | Austrian GP 2024, Qualifying: 5,000 euro fine | Guidelines, 2026-03-06: Unsafe release from a pit stop where the driver is at fault |

All five of the vector search are about an unsafe release. By text, 2 to 5 are; the first is a pit stop where the green light came on with a mechanic still in front of the car.

**2. track limits lap time deleted**

| | By vector | By full text |
|---:|---|---|
| 1 | Abu Dhabi GP 2025, Race: lap time deleted | Bahrain GP 2025, Qualifying: lap time deleted |
| 2 | United States GP 2025, Race: lap time deleted | Miami GP 2026, Sprint Qualifying: lap time deleted |
| 3 | Monaco GP 2024, Race: lap time deleted | Austrian GP 2023, Qualifying: no further action |
| 4 | Monaco GP 2025, Race: lap time deleted | Sporting `40.2u.iii`, 2022-04-29 |
| 5 | Abu Dhabi GP 2024, Race: lap time deleted | Sporting `40.2g.iii`, 2023-08-31 |

By vector, all good, and only since `ef_search` was raised (see below). By text, bad: 3 is an impeding case that mentions a lap time deleted for track limits; 4 and 5 are about repairing damage under parc fermé. The search only asks that every word appears.

**3. impeding another driver in qualifying**

| | By vector | By full text |
|---:|---|---|
| 1 | Guidelines, 2025-05-14: Impeding another driver | Guidelines, 2025-05-14: Impeding another driver |
| 2 | Guidelines, 2026-03-06: Impeding another driver | Guidelines, 2026-03-06: Impeding another driver |
| 3 | Canadian GP 2025, Qualifying: 3 place grid drop | Sporting `37.5`, 2024-02-28 |
| 4 | Sporting `39.4`, 2022-03-15 | Sporting `37.5`, 2023-04-25 |
| 5 | Sporting `39.4`, 2022-02-18 | Miami GP 2024, Sprint Qualifying: 3 place grid drop |

Bad by vector: 4 and 5 are about cars that stop on the track in qualifying. Good by text.

**4. causing a collision**

| | By vector | By full text |
|---:|---|---|
| 1 | Guidelines, 2026-03-06: Causing a collision | Guidelines, 2026-03-06: Causing a collision |
| 2 | Guidelines, 2025-05-14: Causing a collision | Guidelines, 2025-05-14: Causing a collision |
| 3 | Canadian GP 2023, Race: no further action | Hungarian GP 2023, Race: 5 second time penalty, 2 penalty points |
| 4 | Canadian GP 2023, Race: no further action | Monaco GP 2023, Race: 5 second time penalty, 2 penalty points |
| 5 | São Paulo GP 2025, Sprint: 5 second time penalty, 1 penalty point | São Paulo GP 2025, Race: 10 second time penalty, 2 penalty points |

All good.

**5. speeding in the pit lane**

| | By vector | By full text |
|---:|---|---|
| 1 | Sporting `34.7`, 2022-07-19 | Guidelines, 2025-05-14: Speeding in the pit lane during a race by less than 6 km/h |
| 2 | Sporting `34.7b`, 2022-02-18 | Guidelines, 2026-03-06: Speeding in the pit lane during a race by less than 6 km/h |
| 3 | Guidelines, 2025-05-14: Speeding in the pit lane during a race by less than 6 km/h | Monaco GP 2026, Race: 5 second time penalty |
| 4 | Sporting `34.7b`, 2022-03-15 | Monaco GP 2026, Race: 5 second time penalty |
| 5 | Sporting `34.7`, 2022-02-18 | Monaco GP 2026, Race: 5 second time penalty |

All good. By vector, `34.7` and `34.7b` appear in two versions each.

**6. additional power unit elements grid penalty**

| | By vector | By full text |
|---:|---|---|
| 1 | Sporting `28.3`, 2022-07-19 | United States GP 2026, Free Practice 3: 60 place grid drop |
| 2 | Sporting `28.3`, 2022-03-15 | Belgian GP 2026, Qualifying: 10 place grid drop |
| 3 | Sporting `28.3`, 2022-10-19 | Mexico City GP 2026, Qualifying: pit lane start |
| 4 | Sporting `28.3`, 2023-04-25 | Las Vegas GP 2024, Practice 1: 5 place grid drop |
| 5 | Sporting `28.3`, 2022-02-18 | São Paulo GP 2024, Practice 1: 5 place grid drop |

By vector, all five are versions of the same article. By text, 3 is a change of suspension under parc fermé that also used new elements: right, but not the best example.

**7. overtaking behind the safety car**

| | By vector | By full text |
|---:|---|---|
| 1 | Sporting `49.6a`, 2022-02-18 | 2026 Section B `B5.10.6e`, 2026-02-27 |
| 2 | Sporting `49.6c`, 2022-07-19 | 2026 Section B `B5.10.6e`, 2026-04-28 |
| 3 | Sporting `49.5a`, 2025-02-26 | 2026 Section B `B5.10.6e`, 2026-01-01 |
| 4 | Sporting `49.6b`, 2022-02-18 | 2026 Section B `B5.10.6`, 2026-01-01 |
| 5 | Sporting `49.5c`, 2025-02-26 | 2026 Section B `B5.10.6a`, 2026-01-01 |

Weak in both: every result is about the formation laps behind the safety car, whose title has the same words, and none about overtaking during a race. Expected to improve with the reranker (E7.3).

**8. changes to the car in parc fermé**

| | By vector | By full text |
|---:|---|---|
| 1 | Sporting `40.5`, 2024-01-01 | Mexico City GP 2023, Qualifying: pit lane start |
| 2 | Sporting `40.5`, 2022-07-19 | Singapore GP 2023, Qualifying: pit lane start |
| 3 | Sporting `40.5`, 2024-02-28 | United States GP 2023, Sprint: pit lane start |
| 4 | Sporting `40.5`, 2023-04-25 | United States GP 2023, Sprint: pit lane start |
| 5 | Sporting `60.3`, 2024-02-28 | United States GP 2023, Sprint: pit lane start |

Bad by vector: `40.5` is about the checks of the FIA on some cars, and `60.3` about access to the parc fermé after the race. By text, all good.

**9. disqualified because the car was underweight**

| | By vector | By full text |
|---:|---|---|
| 1 | Sporting `35.3`, 2022-02-18 | – |
| 2 | Chinese GP 2025, Race: disqualification | – |
| 3 | Chinese GP 2025, Race: disqualification | – |
| 4 | Belgian GP 2024, Race: disqualification | – |
| 5 | 2026 Section B `B3.2.3`, 2026-01-01 | – |

By vector, all good: it links "underweight" with "below the minimum weight". By text, nothing: no document uses that word.

**10. What is the penalty for ignoring blue flags?**

| | By vector | By full text |
|---:|---|---|
| 1 | Guidelines, 2025-05-14: Failing to respect blue flags or lights on the track | Azerbaijan GP 2022, Race: 5 second time penalty |
| 2 | Guidelines, 2026-03-06: Failing to respect blue flags or lights on the track | Azerbaijan GP 2022, Race: 5 second time penalty, 1 penalty point |
| 3 | Guidelines, 2025-05-14: Failing to respect a black flag on the track | Dutch GP 2022, Race: 5 second time penalty, 1 penalty point |
| 4 | Guidelines, 2025-05-14: Failing to respect a black and orange flag on the track | Hungarian GP 2026, Race: 5 second time penalty |
| 5 | Guidelines, 2026-03-06: Failing to respect a black flag on the track | – |

Bad by vector: 3 to 5 are about other flags. By text, all four are right, and there is no fifth chunk with all the words.

**What they show**

- The two searches complete each other: 8 is only good by text, and 9 only by vector. It supports the fusion of E7.1.
- Near copies of one article fill the vector results (6, 7, 8). The version filter of E7.2 matters more than expected.
- The full-text search needs every word to appear, so a long question can find nothing.

**Indexes in use.** `explain analyze` on Supabase, as `rag_reader`: the vector search reads `chunk_embeddings_text_embedding_3_small_idx` (index scan) and the full-text search `chunks_tsv_idx` (bitmap index scan).

### References

`ts_debug('english', …)` does not divide `B1.6.2a`, against what the design supposed: Postgres takes it for a file name.

| Text | Tokens |
|---|---|
| `B1.6.2a` | `B1.6.2a` |
| `B1.6.2(a)` | `B1.6.2`, `a` |
| `34.14a` | `34.14`, `a` |
| `Article 2 d)` | `Article`, `2`, `d` |

The other spellings are divided, so the exact match on `(code, ref)` is still needed. For `(F1_REGULATIONS, B1.6.2a)` it returns its three versions, one chunk each: from 2026-02-27, 2026-04-28 and 2026-10-01.

## Space

| MB | Before | After |
|---|---:|---:|
| `chunk_embeddings`: vectors | 0.01 | 71.42 |
| `chunk_embeddings`: HNSW index | 0.02 | 69.48 |
| `chunk_embeddings`: primary key | 0.01 | 0.44 |
| `chunks`: rows | 0.01 | 9.91 |
| `chunks`: full-text index | 0.02 | 4.89 |
| `chunks`: unique and primary keys | 0.02 | 0.65 |
| `source_documents` | 22.19 | 22.19 |
| `articles` | 7.23 | 7.23 |
| `decisions`, `decision_cars`, `decision_citations`, `document_links` | 4.11 | 4.11 |
| Other tables | 0.32 | 0.32 |
| System tables and other schemas | 11.73 | 11.76 |
| **Database** | **45.64** | **202.40** |

That is 40.5 % of the 500 MB of the free plan. The complete list, with every index, is the output of `sizes`. The other databases of the server add about 15 MB, in case Supabase counts them.

**Projections.** The sets were measured on the local test database with 8,938 made-up vectors. The first one gives 141.7 MB, against the 141.3 MB of Supabase.

| One embedding set | `vector` | `halfvec` |
|---|---:|---:|
| 1,536 dimensions | 141.7 MB | 71.5 MB |
| 1,024 dimensions | 118.2 MB | 48.2 MB |

The snapshot of E2.8 is counted as one embedding set, `chunks`, `articles`, the tables of decisions and the documents without their text: 171 MB, or 101 MB with `halfvec`.

| Database with | `vector` | `halfvec` |
|---|---:|---:|
| one model and the snapshot | 373 MB | 234 MB |
| two models | 321 MB | 181 MB |
| two models and the snapshot | 492 MB | 282 MB |
| three models and the snapshot | 610 MB | 330 MB |

**The snapshot of E2.8 fits in the 500 MB**, so the fallback of a Postgres container in CI is not needed. There is one condition: with `vector` it does not fit next to the other models of E7.4. Either the sets are loaded one at a time, or the vectors move to `halfvec`, which keeps each number with half the precision. The second is the recommendation, before E6 or E7: it needs a migration, a line in `DECISIONS.md` and a check that the results do not get worse. The `fixed` chunks of E6 will also take space and are not counted here.

## Known limits

- **`B1.2.1` of 2026** (the FIA delegates) is a list in two columns, and the parser of E4 joined items of both: `B1.2.1a` also has the text of another letter. No text is lost. A search for the same pattern found no other article.
- **Article `5` of the Sporting Regulations 2022, issue 03**, has its title cut in two lines, which reaches the header of about 125 sub-articles. It was in force from 2022-01-01 to 2022-02-17, before the first race.
- `34.7b` of the Sporting Regulations, from 2022-02-18, lost its first letter ("n accordance"). The next version is right.
- In `9.4.1` and `9.4.2` the PDF puts the bullet "o" on the line after its item, so two chunks start with a loose "o".
- Six article versions have no text of their own (`Article 16.4` and `16.5` of the Code; `23.5`, `23.7`, `41.3` and `54.2` of the Sporting Regulations). Their chunk is only the header.
- The header says "suspended in full or in part": the database does not store how much of a fine is suspended.
- The 75 decisions of type `other` have no penalty line: they are permissions, changes of schedule and one-off penalties.
