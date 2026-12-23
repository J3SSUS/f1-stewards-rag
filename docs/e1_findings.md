# E1 findings — documents, numbering and terms of use

Checked on 2026-12-13 with a small local sample: 8 event pages, 25 stewards' documents (2022: 2, 2023: 8, 2024: 5, 2025: 7, 2026: 3) and 3 regulation issues. The spike parser ran unmodified. No system code was written.

## Summary

| Question | Answer | Affects |
|---|---|---|
| Do the terms of use allow the plan? | Links and short referenced quotes, yes; republishing documents, no | E3, E14 |
| Is the document list in the HTML? | Yes, no JavaScript needed | E3.2 |
| Did the article numbering change in 2026? | Yes: `33.3`, `34.14 a)` before, `B1.6.3a` in 2026. E9 exists | E9, E10.5 |
| Is the decision template stable since 2022? | Mostly. The `Offence` label became `Infringement` during 2023 | E3.3 |
| Is `pypdf` enough for the regulations? | No: it returns struck-out (repealed) text as if it were in force | E4.2, E4.3 |

## E1.1 Terms of use

Source: [Terms and conditions FIA Website](https://www.fia.com/file/83930/download), 2019, linked from the site footer. This is a plain reading, not legal advice.

- Automated access is not mentioned.
- 3.5: reproducing, copying, distributing or using the content "in any way whatsoever", beyond what the terms provide, needs the FIA's prior written consent. 3.4 names the Sporting Code and the sporting regulations explicitly.
- 3.6: viewing, single printed copies for private non-commercial use, and short referenced quotes are allowed.
- 3.7: content may not be incorporated into another website, application or online service.
- 3.8: deep links are tolerated.
- 3.9: no information or data may be reproduced or used without consent.
- `robots.txt` allows `/documents`, `/system/files` and `/sites/default/files`, and asks for `Crawl-delay: 10`. The spike waited 2 s.

**Consequence.** The PDFs stay local and are never redistributed. The demo links to the original documents and quotes short passages with their reference.

## E1.2 Event pages

- URL: `/documents/championships/fia-formula-one-world-championship-14/season/season-<year>-<id>/event/<Event Name>`. Season ids are not predictable: 2022 → 2005, 2023 → 2042, 2024 → 2043, 2025 → 2071, 2026 → 2072. Read them, and the event names, from the page selectors.
- Every document of the event is in the HTML, with title, link and publication time (CET). `/decision-document-list/nojs/<id>` redirects to the home page: do not use it.
- File paths vary: `/sites/default/files/decision-document/` (2022–2024, names with spaces), `/system/files/decision-document/` (2025–2026) and `/system/files/documents/`.
- 2022 and 2023 titles carry no document number: take it from the PDF.
- `Recalled` documents stay listed without a link. Store them as recalled.
- The season selector also lists tests (for example `Bahrain Tests Season 2025`).

## E1.3 Older decisions

Sixteen of the 25 documents use the decision template. The spike parser extracted the citations correctly in 9, returned none in 6 and a wrong one in 1.

| Difference | Seen in | Effect on the spike parser |
|---|---|---|
| Label `Offence` instead of `Infringement` | 2022, Saudi Arabia 2023 (Austria 2023 already uses `Infringement`) | Citation ends up inside `Fact` |
| `International Sporting Code` without `FIA` | 2023, 2024 | No citation |
| Order `Article 2 d) Chapter IV Appendix L` | 2022 | Incomplete reference |
| `Article 2b` and `Article 2 b)` for the same rule | 2023, 2024 | Two spellings of one reference |
| Nested reference `B1.9.6b.iii` | 2026 | No citation |
| Two codes in one field | Deleted lap times 2025 | One wrong citation |
| First line is not the event name | 2022, Saudi Arabia 2023, documents published as separate PDFs | Wrong `event` |

Penalties are not only sporting: a fine can be partly or fully suspended on a condition (Austria 2023, document 41). Deleted lap times are one document with a table of many cars, so "one decision, one driver" does not hold.

## E1.4 Article numbering

| Conduct | Before 2026 | 2026 |
|---|---|---|
| Pit lane release | Sporting Regulations `34.14 a)` | `B1.6.2a` |
| Failing to serve a penalty | `54.4 (c)` (2023) | `B1.9.6b.iii` |
| Leaving the track, gaining an advantage | `33.3` | Section B, not checked in a decision |
| Collisions, forcing off the track | ISC Appendix L, Chapter IV, Article 2 | Same code |

The change is confirmed, so E9 exists. Numbers may also move between the 2022–2025 seasons; this was not checked.

## E1.5 Other document kinds

- **Summons:** same header, no `Fact` or `Infringement`; the alleged breach is in `Reason`. The decision cites it: `summoned (document 37)`.
- **Right of review:** free text, usually behind a cover page with `Title`, `Description` and `Enclosed`. It cites the reviewed decision as `document number 69`, `Document Number 43` or `Documents 73 and 75`.
- **Protest:** free text, no template fields, header at the end.
- Outcomes are worded freely: "Petition is rejected", "determine to rescind", "the penalty … is removed", "needed to be reversed".

Two cases for the linker:

- **A review can live in another event.** Austria 2023 document 57 reviews document 58 of Canada 2023. The key of a link is event plus document number.
- **A review can have parts.** Monaco 2026 document 98 only admits the petitions; the outcome comes in a later document.

The `Dutch 2025` review is a good test: the decision was rescinded and the penalty points removed, but the 10 seconds had been served and the classification did not change. `rescinded` does not mean "no effect on the race".

## E1.6 Regulation PDFs

All issues from 2022 are listed on `/regulation/category/110` in static HTML. Section B 2026 has issues 01 to 09, and 2027 already has two.

- **Struck-out text is extracted.** Each issue marks additions in pink and deletions in pink with a line through them. `pypdf` returns both. `B1.6.2a` in Issue 09 comes out as "in a manner that creates an unsafe situation for ~~in any way that could endanger~~ Pit Lane personnel". Struck characters: about 4,500 on 23 pages of Section B Issue 09, 1,900 on 16 pages of 2025 Issue 5, 170 on 2 pages of Section B Issue 08. `pdfplumber` exposes character colour and line position, and was enough to detect them.
- **Broken ligatures change the hash.** Issue 08 gives `O=icials` and `Speciﬁc`; Issue 09 gives `Officials` and `Specific`. Comparing the two issues, 203 of about 305 articles look changed; with Unicode NFKC and the `=` → `ff` fix, 90. Part of those 90 is still struck-out text and false headings.
- **Headings** are regular (`B1.6.2 Pit Lane Safety`; `33.3` before 2026), but a cross-reference at the start of a line looks like one: 8 to 15 false headings per issue. Require increasing order.
- **Headers and footers** differ between issues and fall in the middle of articles. The table of contents repeats the headings.
- **Tables** lose their structure but keep the row order, readable as a text block.
- Section B dated 2026-10-01 was published on 2026-10-19: the issue date and the publication date differ.

## E4 spike — International Sporting Code and stewards' guidelines

Checked on 2026-12-22, before writing the E4 spec, on 12 PDFs: Appendix L 2022 to 2026 (the last edition of each year), the Code of January 2022 and June 2026, Appendix H 2026, and the driving standards and penalty guidelines of 2025 and 2026. Only Chapter IV of Appendix L was parsed in full; the Code and Appendix H were checked on some of the cited articles. No system code was written.

**What the decisions cite.** Of 949 ISC citations, 601 point to Appendix L, 289 to articles stored as the body of the Code (228 of them `12.2.1 i)`) and 59 to Appendix H. Appendix L alone, as E4.4 is written, leaves about a third unresolved. No citation has the code `GUIDELINES`; the word "guideline" appears in the `Reason` of 108 decisions.

**Sources**

- The Code and its appendices are listed on `/regulation/category/123` in static HTML.
- **Only the last edition of Appendix L of each year is listed.** The 2026 one is dated 10 December 2026. The March and June 2026 editions exist, but their fia.com URLs answer 403. The date a change came into force within a year is therefore unknown.
- Appendix H is listed for 2025 and 2026 only; 17 citations are from 2022 to 2024.
- The Code states its date of application on the first page ("Application from 26th June 2026").
- The guidelines are not on the F1 regulations page (category 110). They are linked from two FIA news pages (June 2025 and March 2026). No edition before 2025 was found. Appendix B of the Code, the penalty guidelines for misconduct, is listed on category 123 and was not downloaded.

**Format**

- **The Code and its appendices have two columns**, French on the left and English on the right. Cropping the right half with `pdfplumber` gives clean English: no word crosses the middle in Chapter IV, and at most one on the pages checked of the Code.
- **Struck-out text appears here too**: 97 characters in Chapter IV of 2024, and several passages in Appendix H 2026. The line detection from E1.6 works.
- **Page headers fall inside articles** (`ANNEXE L`) and move with the page breaks, so they change the hash. With them removed, only `2 c)` changed after 2023 (a sentence on kerbs, new in the 2024 edition).
- **Chapter IV was renumbered between the 2022 and 2023 editions**: a new Article 5 (pit lane), and the pit exit moved from 5 to 6. `Article 5 b)` is a different rule before and after.
- **Letters move in the Code as well**: `12.2.1.k` is misconduct in 2022 and environmental rules in 2026.
- Appendix H 2026 repeats article 2.5.4.1 on page 176, among the future amendments at the end. These must not be read as text in force.
- **Driving standards guidelines**: one column, with lettered sections (A to J in 2025, A to L in 2026). They fit the article model.
- **Penalty guidelines**: a table of 8 columns (offence, article, and penalty and points for practice, qualifying and race). `pypdf` mixes the columns; `pdfplumber` keeps them, with one row per line of text that has to be joined per offence. Some 2025 tables have 3 or 6 columns.

**Found in E3 data.** 23 citations are stored as `ISC` but belong to the F1 Sporting Regulations (`33.3`, `56.6`, `26.1 a)`…): the Code ends at Article 20. They come from fields that cite both codes. `Article 18.1` (one decision, 2025) is ambiguous.

**Consequences for E4**

- One spec can cover all of E4: the formats are regular.
- Decide whether the Code (Article 12.2.1 at least) and Appendix H enter the scope.
- Decide how to date Appendix L within a year, and what to do with citations that fall in a year when the article changed.
- Fix the 23 citations before E4.5.

## Not checked

- Appendix L outside Chapter IV, Appendix B, and the Code and Appendix H as a whole.
- An offence document as a kind of its own: in 2022 and early 2023 `Offence` is only the older name of `Infringement`.
- Appeals and decisions with other penalties (grid drop, reprimand, disqualification).
