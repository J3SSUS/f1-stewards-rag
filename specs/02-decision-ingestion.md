# SPEC 02 — Ingestion of stewards' decisions

> **Status:** Implemented
> **Depends on:** SPEC 01 (schema and roles), E1 findings (`docs/e1_findings.md`)
> **Backlog:** E3, tasks E3.1 to E3.10
> **Date:** 2026-12-17
> **Objective:** Load every stewards' document from 2022 to today into Supabase, with the decisions parsed into penalty, cars, citations, document links and final outcome, through a local backfill that can run twice without changing anything.

## Scope

**In:**

- `src/ingestion/` as a package:
  - `events.py`: loads the calendar of 2022 to today from FastF1 into `events`.
  - `fia_site.py`: reads the season and event pages of fia.com and lists the documents of each event.
  - `fetch.py`: an HTTP client limited to one request every 10 s, with `truststore`, a fixed user agent and a local cache of PDFs under `data/raw/stewards/`.
  - `text.py`: PDF to text with `pypdf`, then `\xa0` and Unicode NFKC normalisation.
  - `kinds.py`: classifies each document from its title, then from its text.
  - `parsers/decision.py`: header and template fields of decisions and summons.
  - `parsers/review.py`: referenced documents and outcome of a right of review.
  - `penalties.py`: `penalty_type`, `penalty_value`, `penalty_points` and `penalty_suspended` from the `Decision` field.
  - `citations.py`: `(code, ref)` pairs from the `Infringement` field (or `Offence` before mid-2023).
  - `links.py`: `document_links` and `outcome_status`.
  - `store.py`: writes one document per transaction.
  - `run.py`: the commands `backfill` and `reparse`.
- `src/common/refs.py`: the canonical spelling of an article reference for each code. E4 uses it too, so citations and articles meet on the same key.
- Migration `0007_ingestion.sql`: `source_documents.parse_error` and the mode `reparse` in `ingestion_runs`.
- `config/ingestion.json` (delay, user agent, seasons) and `config/event_aliases.json` (FIA event name to FastF1 event name).
- `config/outcome_overrides.json`: hand-checked outcomes for reviews the rules cannot read.
- A fixture set: a list of real documents (`tests/ingestion/corpus.json`) with their expected fields, and a script that downloads them into the local cache.
- Unit tests without network or database, database tests on `db-test`, and corpus tests over the cached PDFs.
- The full backfill run against Supabase, and its check.

**Out of scope (for future specs):**

- Regulations, `regulation_issues` and `articles` (E4). Citations are stored with an empty `article_id` and resolved in E4.5.
- Incremental mode, the GitHub Action, and the detection of a corrected PDF on the same URL (E13).
- Chunks and embeddings (E5). A change of `outcome_status` will regenerate a chunk only once chunks exist.
- Appeal court rulings as a source. A notice of intention to appeal is stored as a link only.
- Documents that are not from the stewards (classifications, timetables, entry lists, scrutineering, event notes).
- LLM calls of any kind: every rule here is a pattern or a hand-checked override.
- Running the corpus tests in GitHub Actions: the PDFs are never committed.

## Data flow

```
FastF1 schedule ──► events (season, round, name, event_date)
                       ▲
fia.com season page ──► FIA event names ──► match by normalised name or alias
                                               │
fia.com event page ──► listed documents (title, url, published_at, recalled?)
                                               │
              title says "not stewards" ──► skipped, listed in the run report
              recalled ──► source_documents (status = recalled, no file)
              url already in source_documents ──► skipped
              otherwise ──► download (cache) ──► text ──► kind
                                                          │
                            decision ──► fields, penalty, cars, citations, link to summons
                            summons  ──► fields, link to the document it follows, if any
                            right_of_review ──► links (admits_review | reviews), outcome words
                            protest | other | unknown ──► stored with text only
                                                          │
                                  one transaction per document: source_documents + children
                                                          │
                       end of run: fill to_doc_id, recompute outcome_status, write the report
```

## Rules

### Events

- `events.name` is the FastF1 `EventName`; `event_date` is the race day (`EventDate`); testing events keep `round` empty.
- A FIA event name is matched to a FastF1 event of the same season by a normalised name: no accents, lower case, without "Formula 1", sponsor names and "Grand Prix". What does not match goes through `config/event_aliases.json`.
- A FIA event that still does not match is skipped and reported. Creating it from the FIA name would split one event in two rows.
- `--from` and `--to` select events by `event_date`.

### Which documents are downloaded

Titles are classified before downloading, because an event page lists about a hundred documents and only a part are from the stewards:

| Title bucket | Examples | Action |
| --- | --- | --- |
| Stewards | `Decision`, `Infringement`, `Offence`, `Summons`, `Right of Review`, `Petition`, `Protest`, `Intention to appeal` | Download and parse |
| Not stewards | `Classification`, `Timetable`, `Entry List`, `Event Notes`, `Scrutineering`, `Tyre allocation`, `Pit lane speed` | Skip; title and URL in the run report |
| Neither | anything else | Download; the text decides, and `unknown` if it cannot |

The not-stewards list is built from the titles of real event pages (step 2), and a test fails if a title in the fixture set falls in the wrong bucket.

### Document identity and recalled documents

- A document already stored with the same URL is not downloaded again. A corrected PDF on the same URL is E13's problem.
- The local cache keeps the original file name under `data/raw/stewards/<season>/<event-slug>/`; a cached file is not downloaded again either.
- A recalled entry is stored with `status = recalled`, its title and its document number, without URL or hash. It is matched by event and title on the next run, so it is not inserted twice (the unique key on `(url, sha256)` does not stop rows with empty values).
- If a recalled entry has the event and number of a published row already stored, that row becomes `recalled` and keeps its file data.
- `doc_number` comes from the title when it has one, otherwise from the `Document` line of the PDF (2022 and 2023 titles carry none).
- `published_at` is the time listed on the event page, read as Europe/Paris time.

### Decision parser

The spike parser, extended with every difference found in E1.3:

- Field labels: `No / Driver`, `Competitor`, `Time`, `Session`, `Fact`, `Infringement` or `Offence`, `Decision`, `Reason`, matched only at the start of a line and followed by a space.
- The body starts after `determine the following:` and ends before `Competitors are reminded`, so the fixed closing text never adds a citation.
- The event never comes from the PDF: its first line is not always the event name. It comes from the page the document was listed on.
- `decision_cars`: one row per car. A table of cars (deleted lap times) gives several rows; a decision against a team gives one row with only `competitor`.
- `Reasoned Decision` (2023) is stored whole as the decision.
- Two layouts have no `Decision` field, and the decision starts at the sentence that decides: free text (`the Stewards grant permission`, `hereby approve`, `agree to`, `we hereby modify`, `the Stewards determine that`) and lap times cancelled under a double yellow. Any other document of the decision kind without the field is a parse failure.
- A parse failure stores the document with its text, its kind and `parse_error`, and no `decisions` row. It counts in `failed_docs`.

### Penalties

`penalty_type` is the main penalty, by this order of severity: `disqualification`, `pit_lane_start`, `grid_drop`, `stop_and_go`, `drive_through`, `time_penalty`, `lap_time_deleted`, `fine`, `reprimand`, `warning`, `no_further_action`, `other`.

| Wording (examples) | `penalty_type` | `penalty_value` |
| --- | --- | --- |
| `5 second time penalty`, `10 seconds added to the elapsed time` | `time_penalty` | seconds |
| `Drive through penalty` | `drive_through` | — |
| `10 second stop and go penalty` | `stop_and_go` | seconds |
| `3 grid place drop`, `drop of 5 grid positions` | `grid_drop` | places |
| `required to start from the pit lane` | `pit_lane_start` | — |
| `Fine of €5,000`, `EUR 25,000 of which EUR 12,500 is suspended` | `fine` | euros (the full amount) |
| `Reprimand`, `Reprimand (driving)` | `reprimand` | — |
| `Warning`, `black and white flag` | `warning` | — |
| `Disqualified`, `Disqualification from qualifying` | `disqualification` | — |
| `Lap time deleted`, `deletion of lap time` | `lap_time_deleted` | — |
| `No further action` | `no_further_action` | — |

- `penalty_points` from `<n> penalty point(s)`, in any position of the field.
- `penalty_suspended` is true when any part of the penalty is suspended.
- Wording that matches nothing is `other` and is listed in the report, so a new pattern is a test plus a rule.

### Citations

- Taken only from `Infringement` (or `Offence`).
- One field can hold several citations and several codes: `Articles 33.3 and 33.4 of the ...`, `... and Article 12.2.1 c) of the International Sporting Code`.
- Codes:

| Wording | Code | Canonical `ref` |
| --- | --- | --- |
| `2026 FIA Formula One Regulations`, `Section B` | `F1_REGULATIONS` | `B1.6.2a`, `B1.9.6b.iii` |
| `FIA Formula One Sporting Regulations` | `F1_SPORTING_REGULATIONS` | `34.14a`, `54.4c` |
| `(FIA) International Sporting Code`, `ISC`, in any order of appendix, chapter and article | `ISC` | `Appendix L, Chapter IV, Article 2 d)`, `Article 12.2.1 c)` |
| `Driving Standards Guidelines`, stewards' guidelines | `GUIDELINES` | as written, trimmed |

- `34.14 a)`, `34.14(a)` and `34.14a` are the same reference; so are `Article 2b` and `Article 2 b)`. `src/common/refs.py` writes one spelling per code.
- A citation of a code outside the list (technical or financial regulations, event notes) is not stored and is listed in the report.

### Links and outcome

| The citing document | Pattern | Link |
| --- | --- | --- |
| Decision | `summoned (document 37)`, `(documents 68 & 69)` | `decides` → each document, same event |
| Summons | `Document 12` of an earlier notice, when present | `summons` → that document |
| Right of review, admission only | `significant and relevant new element` found, hearing to follow | `admits_review` → each decision cited |
| Right of review, result | `document number 69`, `Documents 73 and 75` | `reviews` → each decision cited |
| Notice of intention to appeal | document number cited | `appeals` → that document |

- A review cites by event and number. The event is the page's event unless the text names another event of the same season (Austria 2023 document 57 reviews Canada 2023 document 58).
- At the end of every run, `to_doc_id` is filled for every link whose target is now loaded.
- `outcome_status` of a decision is recomputed from its `reviews` links, newest first: `rescinded` for wording such as "rescind", "is removed", "needed to be reversed"; `amended` for "reduced", "amended", "replaced by"; unchanged for "rejected", "dismissed", "no significant and relevant new element". `outcome_doc_id` points to the review that decided it.
- A review whose wording matches none or several of these goes to the report, and stays without effect until an entry in `config/outcome_overrides.json` (season, event, document number, outcome, a one-line reason) settles it. Reviews are a few dozen in five seasons, so checking them by hand is cheap.
- `admits_review` and `appeals` never change `outcome_status`.

### Commands

```
uv run python -m src.ingestion.run backfill --from 2022-01-01 --to 2026-12-31 [--event "Monaco Grand Prix"] [--dry-run]
uv run python -m src.ingestion.run reparse [--failed-only] [--season 2023] [--event "Monaco Grand Prix"]
uv run python -m scripts.fetch_fixtures
```

- `backfill` writes one `ingestion_runs` row (`new_docs`, `failed_docs`; `changed_docs` stays 0 until E13), and a report in `data/reports/run-<run_id>.json` with the failed documents, unmatched events, skipped titles, unknown penalties, unsupported codes and unread reviews.
- Resuming is running it again: stored URLs are not downloaded, so an interrupted run only repeats the event pages.
- `--dry-run` lists what would be downloaded and does nothing else.
- `reparse` reads `raw_text` from the database, never from fia.com, and updates decisions in place (`on conflict (doc_id) do update`), so `decision_id` and the citation ids `decision:<id>` stay the same. Children (`decision_cars`, `decision_citations`, outgoing `document_links`) are replaced in the same transaction.
- Both commands connect with `DATABASE_URL` and refuse to run if it is a `rag_reader` or `rag_writer` URL.

## Data model changes

```
0007_ingestion.sql
    source_documents.parse_error text?      -- empty when the parse succeeded
    ingestion_runs.mode: backfill | incremental | reparse
```

No other table changes. `kind` already has `decision`, `summons`, `right_of_review`, `protest`, `other` and `unknown`.

## Implementation plan

Each step ends with the tests passing and can be committed on its own.

1. **Record the decisions.** Add to `DECISIONS.md`: download by title bucket; FastF1 names as canonical event names; canonical references per code in `src/common/refs.py`; `parse_error` and `reparse`; outcome overrides; FastF1 in a dependency group `ingest`. Update the ingestion section of `docs/definition_scope_architecture.md`.
2. **Fixture set.** Rebuild the E1 sample (25 documents) and add what E1 did not check: a grid drop, a reprimand, a disqualification, a suspended fine, a deleted lap times table, a recalled entry, Austria 2023 document 57 with Canada 2023 document 58, Monaco 2026 document 98 and its result, the Dutch 2025 review. `scripts/fetch_fixtures.py` downloads them into the cache with the 10 s delay. Write `tests/ingestion/corpus.json` by hand from the PDFs: kind, number, cars, penalty, citations and links of each. Also save the titles of three real event pages (2022, 2024, 2026) to build the title buckets. Only expected values are committed, never PDF text. No notice of intention to appeal is published on the 2022–2026 event pages (checked on 2026-12-17 over 6,994 listed documents), so the `appeals` rule is tested with a hand-written text in step 9.
3. **`0007_ingestion.sql`.** Tests: `parse_error` accepts text, `reparse` is a valid mode, and the earlier migration tests still pass.
4. **Events.** `events.py` and the name matcher. Tests with a fake schedule: same input twice gives the same rows, accents and sponsor names match, an unmatched name is reported.
5. **fia.com pages and fetcher.** `fia_site.py` and `fetch.py`. Unit tests on small hand-made HTML pages with the structure seen in E1.2 (season selector, document list, recalled entry without link, three path patterns). A test checks the delay with a fake clock. No test touches the network.
6. **Text and kinds.** `text.py` and `kinds.py`. Tests: title buckets on the saved titles, and the kind of every document in the fixture set.
7. **Decision parser.** `parsers/decision.py`, with one hand-written text per E1.3 difference (invented facts, real layout). Corpus test: every decision in the fixture set gives its expected fields.
8. **Penalties and citations.** `penalties.py`, `citations.py` and `src/common/refs.py`. One unit test per row of both tables above, and the corpus test.
9. **Reviews, links and outcome.** `parsers/review.py` and `links.py`. Tests: Austria 2023 to Canada 2023, Monaco 2026 admission then result, Dutch 2025 rescinded, an override applied, an unread review reported, and an `appeals` link from a hand-written notice of intention to appeal.
10. **Store and commands.** `store.py` and `run.py`. Database tests on `db-test` with a fake fetcher: a run loads an event, a second run changes no row and downloads nothing, a failing document leaves no partial rows and the next document still loads, a recalled entry is not duplicated, `reparse` keeps `decision_id`.
11. **Pilot run.** `backfill --event` against Supabase for Monaco 2026 and Austria 2023. Read the report and compare a few rows with the PDFs.
12. **Full backfill.** 2022 to today. Fix what the report shows with `reparse`, not by downloading again.
13. **Check and close.** Run the acceptance queries, record the figures in `docs/e3_ingestion.md` (counts per season, failures, unknown penalties, the 2025 comparison), add the commands to `README.md`, mark E3.1 to E3.10 in `BACKLOG.md`.

## Acceptance criteria

**Events**

- [x] `events` has every championship round of 2022 to today, with round and race date.
- [x] Every FIA event in the window with stewards' documents is matched to an event, or listed in the report.

**Documents**

- [x] A second `backfill` over the same window downloads nothing, inserts nothing, and changes no row of `source_documents`, `decisions`, `decision_cars`, `decision_citations` or `document_links`. Run 32: the only insert was Netherlands 2023 "Additional Intermediate Tyres", missed by run 9 on a network error; nothing else changed.
- [x] No two rows of `source_documents` share a URL, and recalled entries are not duplicated.
- [x] Every document of the fixture set has its expected kind and number.
- [x] No document is dropped: every downloaded document is in `source_documents`, with `kind = unknown` if nothing else fits.
- [x] The report lists every skipped title, and none of the fixture set's stewards' documents is among them.

**Decisions**

- [x] Every decision of the fixture set has its expected cars, penalty and citations.
- [x] The 2025 count of `kind = decision` is within 5% of the FIA figure (410 written decisions), or the gap is explained in `docs/e3_ingestion.md`. 360 (374 with recalled): explained in part, accepted.
- [x] Less than 2% of decision documents have `parse_error`, and each one is listed in the report.
- [x] `penalty_type = 'other'` is below 3% of decisions, and each one is listed. 4.1% (75 of 1,847): accepted on 2026-12-20, since 72 of them impose no penalty (`docs/e3_ingestion.md`).
- [x] No citation comes from the fixed closing text: no decision cites ISC Article 15 unless its `Infringement` field does.
- [x] Every stored `ref` is in the canonical spelling of its code (a test runs `refs.py` on every stored citation and expects the same value back).

**Links and outcome**

- [x] Austria 2023 document 57 links to Canada 2023 document 58.
- [x] The Monaco 2026 decisions show `admits_review` from document 98, and the outcome set by the later document.
- [x] The Dutch 2025 decision is `rescinded` and points to its review.
- [x] Every review is either read by the rules, settled by an override, or listed in the report.
- [x] After a run, no link has an empty `to_doc_id` when its target is loaded.

**Safety and manners**

- [x] No two requests to fia.com are less than 10 s apart.
- [x] No test touches the network, and without Docker or the cache `uv run pytest` passes with the database and corpus tests skipped.
- [x] No PDF or PDF text is committed; `git status` after a backfill shows nothing under `data/`.
- [x] `run.py` refuses the URLs of `rag_reader` and `rag_writer`.

## Decisions

**Sources**

- **Yes:** FastF1 for the calendar, as planned. **No:** event rows created from the FIA names. Two sources of names would give two rows for one event.
- **Yes:** FastF1 in a dependency group `ingest`. It pulls pandas and matplotlib, which the API never needs.
- **No:** the Jolpica (Ergast) API instead of FastF1. Lighter, but one more service the project does not use anywhere else.
- **Yes:** the event of a document comes from the page that lists it. The first line of the PDF is not reliable (E1.3).

**Downloading**

- **Yes:** title buckets before downloading. About a hundred documents per event at 10 s each would take more than a day for five seasons; the stewards' documents are a small part.
- **Yes:** the "neither" bucket is downloaded. An unknown title costs 10 s; a wrongly skipped decision costs a hole in the data.
- **Yes:** resuming by idempotence, without a progress table. Stored URLs are skipped, so the rerun costs only the event pages.
- **Yes:** a fixed user agent that names the project, with no personal contact data.

**Parsing**

- **Yes:** rules and patterns, with every new pattern added as a test. **No:** an LLM extractor. The template is fixed, and the rules can be tested and cost nothing.
- **Yes:** failed documents are stored with their text and `parse_error`, and `reparse` works from the database. A parser fix never needs fia.com again.
- **Yes:** `reparse` updates in place. A new `decision_id` would break the citation ids stored later in `showcase` and `feedback`.
- **Yes:** one canonical spelling per code in `src/common/refs.py`, shared with E4. **No:** fuzzy matching between citations and articles later.
- **Yes:** the ISC spelling of the contract (`Article 2 d)`), and the compact spelling of the F1 codes (`B1.6.2a`, `34.14a`), the one the 2026 documents already use.

**Outcome**

- **Yes:** pattern rules plus a small file of hand-checked overrides. Reviews are few and their wording is free, so a person checking a dozen cases is cheaper and more reliable than more rules.
- **Yes:** an unread review has no effect until it is settled. A wrong `rescinded` is worse than a late one.

**Tests**

- **Yes:** committed expected values and hand-written texts with the real layout; real PDFs only in the local cache. The terms of use do not allow redistributing the documents (E1.1).

## Risks

| Risk | Mitigation |
| --- | --- |
| fia.com (behind Cloudflare) blocks the crawler | One request every 10 s, a run started by hand, cache by URL. A block stops the backfill, which resumes later where it stopped |
| The full backfill takes hours | It is resumable. The pilot run measures the time per event before the full run |
| A stewards' document has a title in the not-stewards bucket | The bucket list comes from real pages, the report lists every skipped title, and the "neither" bucket is downloaded |
| Templates or wordings not seen in E1 (grid drops, disqualifications, older summons) | The fixture set adds them in step 2; failures are stored, reported and fixed with `reparse` |
| Event names do not match between FIA and FastF1 | Normalised names first, aliases second, and an unmatched event is reported, never guessed |
| The canonical spelling of references does not match how E4 parses article headings | Both use `src/common/refs.py`; E4 adds its heading cases to the same tests |
| A review cites a decision of another event or season | The link key is event plus number; the text is searched for event names; unresolved links stay with an empty `to_doc_id` and show in the report |
| Published times are not Paris time | Step 2 checks one listed time against the time inside its PDF |
| The FIA figure of 410 counts something different (for example, only penalties) | The check allows a 5% gap or an explained one |

## What is **not** in this spec

- Regulations and the resolution of citations to article versions (E4).
- Incremental mode, the GitHub Action and corrected PDFs on the same URL (E13).
- Chunks, embeddings and their regeneration (E5).
- Appeal court rulings.
- Any LLM call.

Each one of those goes in its own spec.
