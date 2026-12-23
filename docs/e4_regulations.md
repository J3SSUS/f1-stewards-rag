# E4 regulations — figures and checks

The regulations that the stewards apply in 2022 to 2026 are in Supabase, split into articles, and the citations of the decisions are linked to them. They were loaded with `src.ingestion.run regulations` (spec 03) on 2026-12-22 and 2026-12-23. Figures as of run 43.

## Commands

```bash
# List the issues and their dates in force. Downloads no PDF.
uv run python -m src.ingestion.run regulations --dry-run
# Load them, or load them again from the cache after a parser fix.
uv run python -m src.ingestion.run regulations [--code ISC] [--season 2026]
```

With every PDF in the cache, a full load takes 3 to 6 minutes. The report of each run is `data/reports/run-<id>.json`, which is not committed.

## Articles

| Code | Document | Issues | Different articles | Versions |
|---|---|---:|---:|---:|
| `F1_SPORTING_REGULATIONS` | Sporting Regulations 2022 to 2025 | 21 | 1,853 | 3,198 |
| `F1_REGULATIONS` | Section A 2026 | 3 | 428 | 455 |
| `F1_REGULATIONS` | Section B 2026 | 6 | 1,054 | 1,643 |
| `ISC` | International Sporting Code | 6 | 968 | 1,228 |
| `ISC` | Appendix L, Chapters III and IV | 5 | 56 | 75 |
| `ISC` | Appendix H, Article 2 | 2 | 181 | 188 |
| `GUIDELINES` | Driving Standards | 2 | 12 | 20 |
| `GUIDELINES` | Penalties | 2 | 106 | 187 |
| | **Total** | **47** | **4,658** | **6,994** |

Two large steps are real changes of the FIA, not parsing noise: issue 04 of the Sporting Regulations 2022 replaced the numbering of issue 03 (804 new references, 630 removed), and issue 05 of Section B changed 412 articles.

**Issues left out.** 298 listed documents, each with its reason in the report: 236 out of scope, 33 of another season, 11 replaced before their season, 9 marked-up editions, 7 power unit sporting regulations, 1 replaced by a later version of the same issue, and 1 with no issue number or date in its title.

**Dates.** No two issues of one code and section overlap, and the F1 regulations cover every day of 2022 to 2026. Ten issues have a date more than 7 days away from the one listed on fia.com; they are in the report (`days_apart`).

**Size.** `articles` 7.4 MB, `source_documents` 22 MB, the whole database 46 MB of the 500 MB.

## Citations

| `resolution` | Citations |
|---|---:|
| exact | 2,157 |
| parent | 0 |
| uncertain | 92 |
| unresolved | 17 |
| **Total** | **2,266** |

**99.2% of the citations have an article** (the spec asks for 97%). Every linked version was in force on the event date.

- **Unresolved (17):** all cite Article 2.5 of Appendix H in 2022, 2023 and 2024. fia.com lists only the editions of 2025 and 2026, and the spec decided not to present a later text as the one in force.
- **Uncertain (92):** 64 cite `Appendix L, Chapter IV, Article 2 c)` in 2024, 5 cite Chapter III, Article 5 or Chapter IV, Article 5 f) in 2023, and 23 cite Appendix H in 2025, which has no earlier edition to compare with. fia.com keeps only the last edition of each year, so the text on the date of the event cannot be confirmed.

Against the citations before the load, every `decision_id` is the same and these changed:

| Change | Citations |
|---|---:|
| Code `ISC` corrected to `F1_SPORTING_REGULATIONS` | 23 |
| `ISC`, `Article 18.1` removed: it is an article of the event notes (2025) | 1 |
| `B4.1.1` added in two decisions of Azerbaijan 2026, not read before | 2 |
| `B1.8.4a` and `B3.3.1` moved to `F1_REGULATIONS`: the document calls them Sporting Regulations (2026) | 2 |

## Checks

**Read against the PDF.** 100 random articles, 10 per group: the F1 regulations of each season from 2022 to 2026, the Code, Appendix L, Appendix H, the Driving Standards and the Penalties. Claude compared each parsed article with the image of its page (the text of the PDF for four of them). Reference, parent, title and text are right in all of them. Two articles of Appendix L (`Chapter III, Article 3.2` and `3.3`) lack their table, as explained below.

**Second run.** Run 43 loaded the 47 issues again. No PDF was written, and `source_documents`, `regulation_issues`, `articles` and `decision_citations` were identical, row by row.

**Queries.** 0 references that `src/common/refs.py` would write in another way, 0 articles without their parent, 0 page headers in the `ISC` articles, 0 equal texts in two versions of consecutive issues, 0 `ISC` citations above Article 20. `Appendix L, Chapter IV, Article 2 d)` has one version and `2 c)` has two.

**Text that changes and comes back.** 119 articles return to an earlier text in a later issue, which could mean struck-out text that was not detected. Only a sample was read, during the local tests: most were real changes of the FIA, and a few were noise of the PDF, such as `doso` for "do so" in issue 05 of 2023. The full list is in the report (`changed_back`).

## Warnings

The automatic checks give 169 warnings. The same one repeats in each issue of a document, so there are far fewer causes. Each distinct warning was looked up in one of its PDFs: what the FIA printed explains it, or it is a table.

| Warning | Count | Cause |
|---|---:|---|
| Gap between two numbers or letters | 83 | See the list below |
| Marker read as text | 36 | A list with a second series of letters inside one article (`A7.12.7`, `6.2b` of 2022), a repeated letter (`B11.3.5`, `B1.10.2`, `19.4`), empty letters left by an edit (`40.2` of 2022, `B5.15.1`), or a cross-reference at the start of a line (`54.3`) |
| Letter read as text, Appendix H 2.8.4 | 22 | A second list of letters in the same article |
| Table left out | 19 | Tables of Appendices L and H |
| Lower number after a higher one, read as text | 6 | A cross-reference at the start of a line (`2.4.4` in the Code), or a number printed twice (`23.6` of 2025, `B1.4.3`) |
| Article under another title | 3 | Section B issue 04 prints `B3.4.1` to `B3.4.3` under the title `B3.3`. They are stored as `B3.3.1` to `B3.3.3` |

Causes of the gaps:

- **The Code** goes from `10.6.2` to `10.6.3.a` without printing `10.6.3`, and the same in 2.3.6, 2.6.4, 9.10, 11.7, 11.9, 14.1, 14.4 and 15.4. The child hangs from the closest parent that exists.
- **Missing numbers or letters** in the F1 regulations: `30.5` l and m (2022), `30.5h` vi (2024, 2025), `A3.6.5` d, `A6.1.2b` v (printed as a second iv), `A8.2.2` and `A8.2.7` (issue 01).
- **`A9.3.2` b** is printed without its dot, so its text stays in letter a.
- **`B1.2.1`** prints its list in two columns, and the letters of the right column stay in the text of the left one.
- **Appendix H** starts at Article 2 because only that article is loaded, and its 2026 edition does not print `2.5.5.1`.

## Known limits

- The tables of Appendices L and H are not in the text of their article.
- The appendices of the F1 regulations, the general notes of the penalty table and its footnotes are not loaded.
- Article 20 of the Code (the definitions) is one article of about 19,000 characters. E5 has to split it.
- An offence of the penalty table that the FIA renamed between 2025 and 2026 counts as another article.
- `Appendix L, Chapter IV, Article 4 d)` could be marked `uncertain` in 2022 without reason, because the 2021 PDF breaks its paragraph in another way. No citation is affected today: the two that cite it are `exact`.
- Two hashes of the fixture set (`B1.6.2a` of issue 09 and `Article 12.2.1 c)` of the Code 2026) come from Claude's reading of the PDF, not from a second reader.

## Runs

Runs 33 to 36 were the pilot. Run 37 stored the 47 issues and lost its connection while linking the citations; it is marked `failed`, and since then the end of a run reconnects once. Run 38 repeated the load and run 39 reparsed every decision (1 h 32 min). Run 39 reports one failed document, the circuit drawing of Saudi Arabia 2022 without text, known since E3.

After the change of the hash rule (`DECISIONS.md`, 2026-12-22), the stored hashes were computed again from the stored text, run 40 merged the versions that differed only in spaces (7,115 to 6,994 rows), and runs 41 and 42 reparsed Great Britain and Mexico City 2026, the only two events with citations that the new code rule changes.
