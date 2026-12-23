# SPEC 03 — Ingestion of regulations and citation resolution

> **Status:** Implemented
> **Depends on:** SPEC 01 (schema and roles), SPEC 02 (decision ingestion), E1 findings and E4 spike (`docs/e1_findings.md`)
> **Backlog:** E4, tasks E4.1 to E4.6
> **Date:** 2026-12-22
> **Objective:** Load the F1 regulations, the International Sporting Code with the parts of Appendices L and H that decisions cite, and the stewards' guidelines as article versions, and link each citation to the version in force on the event date.

## Scope

**In:**

- **Documents loaded**
  - F1 Sporting Regulations 2022 to 2025 and Sections A and B of 2026: every issue in force on at least one day of its season.
  - International Sporting Code 2022 to 2026: every clean edition listed, whole.
  - Appendix L 2022 to 2026: Chapters III and IV of the last edition of each year. Appendix L 2021 is downloaded only to compare it with 2022, and is not stored as an issue.
  - Appendix H 2025 and 2026: Article 2.
  - Driving standards guidelines and penalty guidelines, 2025 and 2026.
- **New modules in `src/ingestion/`**
  - `regulation_sources.py`: lists the issues on the two regulation pages of fia.com and picks the ones to load.
  - `layout.py`: PDF to clean text with `pdfplumber`: drops struck-out text, page headers and footers, crops the English column, repairs ligatures.
  - `parsers/regulation.py`: F1 regulations to a tree of articles.
  - `parsers/isc.py`: the Code and Appendices L and H to a tree of articles.
  - `parsers/guidelines.py`: one article per lettered section, and one per offence of the penalty table.
  - `versions.py`: compares each article with its current version and extends it or opens a new one.
  - `resolve.py`: links each citation to an article version and sets its `resolution`.
- **Changes to existing modules**
  - `run.py`: the command `regulations`; `backfill` and `reparse` resolve citations at the end.
  - `citations.py`: a field that cites two codes gives each article its own code (23 citations are wrong today), and Section A is accepted.
  - `src/common/refs.py`: the article headings of each code and the references of the guidelines.
  - `fetch.py` and `store.py`: a cache under `data/raw/regulations/`, and writing issues and articles.
- Migration `0008_regulations.sql`: `decision_citations.resolution`, also shown in `v_decision_citations`.
- `config/regulation_sources.json`: the pages to read, the direct URLs of the guidelines, and hand-checked dates where a document gives none.
- `pdfplumber` in the dependency group `ingest`.
- Automatic checks on every issue (order, gaps, leftover headers), and a manual check of about 100 articles.
- The full load against Supabase, a `reparse` of the decisions, and a report in `docs/e4_regulations.md`.

**Out of scope (for future specs):**

- Issues replaced before their season started, the 2027 regulations, and the 2026 power unit sporting regulations.
- Sections C to F of the 2026 regulations, and technical and financial regulations of any year.
- The rest of Appendices L and H, and every other appendix, including Appendix B (penalties for misconduct).
- Editions that fia.com does not list or refuses to serve, such as the March and June 2026 editions of Appendix L.
- Equivalence between old and 2026 article numbers (E9).
- Chunks and embeddings (E5), incremental mode and corrected PDFs on the same URL (E13).
- LLM calls of any kind.

## Data model

```
0008_regulations.sql
    decision_citations.resolution text not null default 'unresolved'
        -- exact | parent | uncertain | unresolved
        -- check: article_id is empty if and only if resolution = 'unresolved'
    v_decision_citations: new last column `resolution`
```

No other table changes. `regulation_issues` and `articles` are filled for the first time.

**`source_documents`**: one row per PDF, with `kind` = `regulation` or `guidelines` and an empty `event_id`. `raw_text` keeps the text as `pypdf` returns it; `norm_text` keeps the clean text the parser reads.

**`regulation_issues`**

| Document | `code` | `section` | `issue_no` | `effective_from` |
| --- | --- | --- | --- | --- |
| Sporting Regulations 2022–2025 | `F1_SPORTING_REGULATIONS` | empty | `5`, `6 V2` | Issue date, or 1 January of the season if earlier |
| F1 Regulations 2026 | `F1_REGULATIONS` | `A`, `B` | `09` | Same rule |
| The Code | `ISC` | empty | application date | "Application from" on the first page |
| Appendices L and H | `ISC` | `Appendix L`, `Appendix H` | date of the edition | 1 January of its year |
| Guidelines | `GUIDELINES` | `Driving Standards`, `Penalties` | `4.1`, `01` | Date in the document, or in `config/regulation_sources.json` |

`effective_to` is the day before the next issue of the same code and section, across seasons. For the last issue of the 2022–2025 Sporting Regulations, and for each edition of an appendix, it is 31 December.

When the same issue is listed twice, one is loaded: v2 over v1 (issue 6 of 2024), and the clean edition over the marked-up one (the Code).

**`articles`**

| Code | `ref` | `parent_ref` |
| --- | --- | --- |
| `F1_REGULATIONS` | `B1.6.2a`, `B1.9.6b.iii` | `B1.6.2`, `B1.9.6b` |
| `F1_SPORTING_REGULATIONS` | `34.14a` | `34.14` |
| `ISC` | `Article 12.2.1 i)` | `Article 12.2.1` |
| `ISC` | `Appendix L, Chapter IV, Article 2 d)` | `Appendix L, Chapter IV, Article 2` |
| `GUIDELINES` | `Driving Standards, B` | empty |
| `GUIDELINES` | `Penalties, Causing a collision` | empty |

- Each row holds only its own text, never the text of its children. An article with only a heading stores the heading as its text.
- `text_sha256` is computed on the clean text without whitespace, so a new line break, or a space left by struck-out text, is not a new version.
- Versions are compared inside one code and section, in order of `effective_from`. An article that disappears and comes back gets a new row.

**`resolution`**, first rule that applies:

| Value | When | `article_id` |
| --- | --- | --- |
| `unresolved` | No issue covers the event date, or neither the article nor any parent exists in it | empty |
| `uncertain` | Appendix L or H, and the article differs from the previous year's edition, is new in this one, or has no previous edition to compare | the version of that year |
| `parent` | The cited level does not exist, but a level above it does | the nearest parent |
| `exact` | Everything else | the cited article |

The 2022 edition of Appendix L is compared with the cached 2021 one. Appendix H 2025 has no previous edition, so its citations are `uncertain`.

## Implementation plan

Each step ends with the tests passing and can be committed on its own.

1. **Update the project documents.** With the `DECISIONS.md` lines already recorded, bring the corpus, the data model and the ingestion section of `docs/definition_scope_architecture.md`, and tasks E4.4 and E4.6 of `BACKLOG.md`, in line with them.
2. **Fix the citations.** In `citations.py`, each article takes the code named next to it, and Section A is accepted. One test per wording of the 23 wrong citations, plus the 2025 decision that cites `18.1`. The corpus test of spec 02 still passes.
3. **`0008_regulations.sql`.** The column, its two checks and the view. Tests: a row with `article_id` and `unresolved` is rejected, `rag_reader` still reads the view, and the earlier migration tests pass.
4. **Sources and cache.** `regulation_sources.py`, `config/regulation_sources.json` and the cache under `data/raw/regulations/`. Unit tests on small hand-made pages: issues replaced before their season are left out, 2027 and power unit issues are left out, v2 wins over v1, clean wins over marked-up.
5. **Command `regulations --dry-run`.** With `--code` and `--season` as filters. Prints the issues with their dates in force, and downloads nothing. Compare the list with the pages by hand.
6. **Fixture set.** Download one PDF per format into the cache: Sporting Regulations 2022 and 2025, Section B 2026 issues 08 and 09, Section A 2026, the Code 2022 and 2026, Appendix L 2022 and 2024, Appendix H 2026, and the four guidelines. Write by hand `tests/ingestion/regulations_corpus.json`: expected references, titles, parents and the SHA-256 of a few articles. No PDF text is committed.
7. **Layout.** `layout.py` with `pdfplumber`. Tests on small PDFs generated in the test: struck-out text, two columns, a header inside an article, broken ligatures. Corpus test: the repealed wording of `B1.6.2a` in issue 09 is gone.
8. **F1 regulations parser.** `parsers/regulation.py` and its heading cases in `refs.py`. Tests: a cross-reference at the start of a line is not a heading, the table of contents gives no article, a table stays as a text block.
9. **Code and appendices parser.** `parsers/isc.py`. Tests: only the English column, only Chapters III and IV of L and Article 2 of H, and the section "MODIFICATIONS FOR 2027" gives no article.
10. **Guidelines parser.** `parsers/guidelines.py`. Tests: sections A to L in 2026, and one article per offence with its sanctions and points per session.
11. **Versions and store.** `versions.py` and `store.py`, one transaction per issue. Database tests: an unchanged article keeps one row over two issues, a changed one gets a second row, a removed one closes, and loading twice changes nothing.
12. **Citation resolution.** `resolve.py`, called at the end of `regulations`, `backfill` and `reparse`. Database tests: one case per value of `resolution`, an event on the first and last day of an issue, and a `reparse` that ends with the same links.
13. **Pilot load.** Apply the migration, then load Section B 2026 and Appendix L into Supabase. Read the report and compare 10 articles with the PDFs.
14. **Full load.** Every issue, then `reparse` of the decisions. Parser fixes are rerun from the cache, not downloaded again.
15. **Check and close.** The manual check of about 100 articles, the acceptance queries, the figures in `docs/e4_regulations.md`, the command in `README.md`, and E4.1 to E4.6 in `BACKLOG.md`.

## Acceptance criteria

**Issues**

- [x] `regulation_issues` has every issue that `--dry-run` selects, and the report lists every issue left out with its reason.
- [x] Two issues of the same code and section never overlap in dates, and the F1 regulations leave no day of 2022 to 2026 uncovered.
- [x] Issues whose own date differs from the listed publication date by more than 7 days are in the report.
- [x] A second `regulations` run downloads no PDF and changes no row of `source_documents`, `regulation_issues`, `articles` or `decision_citations`.

**Articles**

- [x] An article with the same text in two consecutive issues has one row, not two.
- [x] Every article of the fixture set has its expected reference, title, parent and hash.
- [x] No article contains struck-out text: the repealed wording of `B1.6.2a` is absent from issue 09.
- [x] No article of the `ISC` code contains a page header (`ANNEXE L`, `APPENDIX L`, `Publié le`) or text of the French column.
- [x] Appendix L 2023 to 2026 gives one version of `Chapter IV, Article 2 d)` and two of `Chapter IV, Article 2 c)`.
- [x] Every stored `ref` comes back unchanged from `src/common/refs.py`, and every `parent_ref` exists in the same issue.
- [x] The automatic checks (order, gaps, leftover headers) run on every issue, and each warning is fixed or explained in `docs/e4_regulations.md`.
- [x] The manual check covers 10 articles per season of the F1 regulations and 10 for each of the Code, Appendix L, Appendix H and the two guidelines, with every problem found fixed or recorded.

**Citations**

- [x] No `ISC` citation points to an article of the Code above 20, and the 23 wrong citations have the code `F1_SPORTING_REGULATIONS`.
- [x] After the `reparse`, every `decision_id` is the same as before.
- [x] Every citation has a `resolution`, and `article_id` is empty only when it is `unresolved`.
- [x] At least 97% of the citations have an `article_id`, or the gap is explained in `docs/e4_regulations.md`.
- [x] Every `unresolved` citation is in the report with its reason.
- [x] Every linked version was in force on the event date.
- [x] Every citation of `Appendix L, Chapter IV, Article 2 c)` from 2024 is `uncertain`, and those from 2025 are `exact`.

**Safety and manners**

- [x] No two requests to fia.com are less than 10 s apart.
- [x] No test touches the network, and without Docker or the cache `uv run pytest` passes with the database and corpus tests skipped.
- [x] No PDF or PDF text is committed.
- [x] `regulations` refuses the URLs of `rag_reader` and `rag_writer`.

## Decisions

**Scope**

- **Yes:** one spec for all of E4. The spike showed that the unknown formats are regular, and the epic closes with one result: every citation linked. **No:** a separate spec for the ISC and the guidelines.
- **Yes:** the whole Code and Article 2 of Appendix H, not in the backlog. More than a third of the ISC citations point outside Appendix L.
- **No:** Appendices L and H whole. Licences, medical rules and rescue are never applied in the decisions, and would add noise to the search.
- **No:** Appendix B. Its format was not checked, and no citation points to it.
- **No:** issues replaced before their season. No decision can depend on them, and their dates in force would overlap.

**Dates**

- **Yes:** the issue date as the start, never before 1 January of the season. **No:** the listed publication date, which can be that of a later upload.
- **Yes:** each edition of Appendices L and H covers its whole year, because fia.com lists only the last one. A citation of an article that changed that year is linked and marked `uncertain`. **No:** leaving it unlinked, which loses a link that is probably right.
- **Yes:** Appendix L 2021 is downloaded only to compare. One download avoids marking every 2022 citation as uncertain.
- **No:** Appendix H 2025 for the events of 2022 to 2024. It would present a later text as the one in force.

**Articles**

- **Yes:** each row holds only its own text. A change in `B1.6.2a` creates one version, not three. **No:** parents with the text of their children. Whoever needs the whole article joins it by `parent_ref`.
- **Yes:** one row per offence of the penalty table, so a question about a collision finds only that sanction. **No:** one row per page.

**Parsing**

- **Yes:** `pdfplumber` for these documents. `pypdf` returns struck-out text as if it were in force, and mixes the columns of the penalty table. **No:** replacing `pypdf` in the decisions parser, which already works.
- **Yes:** rerunning from the cached PDFs after a parser fix. The stored text does not say what was struck out.
- **Yes:** rules with tests. **No:** an LLM extractor, as in spec 02.

**Citations**

- **Yes:** `resolution` in the database, so the evaluation can leave out uncertain cases. **No:** only in the report.
- **Yes:** linking to the parent when the cited level does not exist, marked `parent`. **No:** fuzzy matching.
- **Yes:** fixing the rule in `citations.py` and running `reparse`. **No:** an overrides file. The mistake is ours, not the document's.

**Commands and checks**

- **Yes:** a separate command `regulations`, recorded in `ingestion_runs` with mode `backfill`. It is the first load of a source, so no new mode is needed.
- **Yes:** about 100 articles checked by hand and automatic checks on every issue. **No:** 10 per issue, more than 400 in total.

## Risks

| Risk | Mitigation |
| --- | --- |
| Struck-out text is not detected in some issue (another line style or colour) | The automatic check lists articles that change and change back between issues; the manual check covers every season |
| A cross-reference is read as a heading, or a heading is missed | Headings must follow increasing order; gaps are reported for every issue |
| Text differences that are only extraction noise open false versions | Ligatures, whitespace and page headers are cleaned before hashing; the report gives the share of articles that change per issue |
| The layout differs in issues the spike did not open (2022 to 2024, the Code of 2023 to 2025) | The fixture set has the oldest and newest of each format; the pilot runs before the full load |
| The parser fix of the citations changes citations that were right | The report of the `reparse` compares citations before and after; only the 23 known ones and those of Section A may change |
| fia.com replaces or removes a file | The cache keeps what was downloaded; a missing file is reported and does not stop the run |
| The dates of the guidelines are not in the document | Hand-checked dates in `config/regulation_sources.json`, each with its source |
| Two offences of the penalty table have the same name | The parser fails on a repeated reference, and the group heading is added to both names |
| The clean text takes too much of the 500 MB | Table sizes are recorded in `docs/e4_regulations.md`; E5.5 measures the whole database |

## What is **not** in this spec

- The 2027 regulations, technical and financial regulations, and Sections C to F of 2026.
- The rest of Appendices L and H, and Appendix B.
- The equivalence between old and 2026 article numbers (E9).
- Chunks and embeddings (E5).
- Incremental mode and corrected PDFs on the same URL (E13).
- Any LLM call.

Each one of those goes in its own spec.
