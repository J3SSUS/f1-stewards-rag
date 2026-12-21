# E3 ingestion — figures and checks

The stewards' documents of the 2022 to 2026 seasons are in Supabase. They were loaded with `src.ingestion.run` (spec 02) between 2026-12-17 and 2026-12-20: one backfill per season, then one `reparse` after each parser fix. Figures as of 2026-12-20, after run 32.

## Commands

```bash
# Load or resume a window. Stored URLs are never downloaded again.
caffeinate -i uv run python -m src.ingestion.run backfill --from 2025-01-01 --to 2025-12-31
# Rebuild parses from the stored text after a parser fix (no request to fia.com).
uv run python -m src.ingestion.run reparse --season 2025 --event "Belgian Grand Prix"
```

A season takes 1.5 to 2.2 hours, because fia.com asks for 10 s between requests (`robots.txt`). `caffeinate` keeps the Mac awake. Every run writes a row in `ingestion_runs` and a report in `data/reports/run-<id>.json`, which is not committed.

## Per season

| Season | Documents | Recalled | Decisions | Recalled decisions | `other` penalty | Skipped titles |
|---|---:|---:|---:|---:|---:|---:|
| 2022 | 503 | 0 | 275 | 0 | 7 | 704 |
| 2023 | 556 | 0 | 310 | 0 | 26 | 733 |
| 2024 | 611 | 7 | 350 | 6 | 15 | 786 |
| 2025 | 574 | 18 | 360 | 14 | 11 | 821 |
| 2026 | 831 | 18 | 552 | 11 | 16 | 875 |
| **Total** | **3,075** | **43** | **1,847** | **31** | **75** | |

"Decisions" counts the published documents of kind `decision`; each has one row in `decisions`. "Skipped titles" are the titles classified as never coming from the stewards (classifications, grids, notes of the Race Director...). They are listed in the backfill report of their season and never downloaded.

Published documents by kind: 1,847 decisions, 785 summonses, 316 other, 61 unknown, 13 reviews, 10 protests.

## Decisions

**Parse errors: 0 decisions.** Every failure reported during the backfills was fixed in the parser, with a test, and reparsed. The new wordings were mostly free-text decisions without a `Decision` field (a race distance reduced, a permission to start, a session stopped, a curfew exemption), plus the 2026 list of cars eligible to start. The one `parse_error` left in the database is a circuit drawing of Saudi Arabia 2022 (`Event Drawings - Correction`) whose PDF gives no text; it is stored as `unknown`.

**Penalties.**

| `penalty_type` | Decisions |
|---|---:|
| no_further_action | 387 |
| lap_time_deleted | 372 |
| time_penalty | 295 |
| fine | 214 |
| grid_drop | 155 |
| reprimand | 105 |
| pit_lane_start | 105 |
| warning | 94 |
| other | 75 |
| disqualification | 22 |
| drive_through | 14 |
| stop_and_go | 9 |

**`other` is 4.1% of decisions, above the 3% of the spec.** The gap is accepted (decision of 2026-12-20): 72 of the 75 impose no penalty, so no penalty type fits them.

| What the decision does | Decisions |
|---|---:|
| Permission to start (107% rule, a request from the team, a list of eligible cars) | 42 |
| Session or programme changed (session extended or stopped, race distance reduced, schedule) | 11 |
| Driver change or replacement | 9 |
| Withdrawal of a car at the team's request (Saudi Arabia 2022 doc 42, Azerbaijan 2023 doc 39, Spain 2025 doc 28) | 3 |
| Curfew exemption | 4 |
| Measures against the promoter after spectators entered the track (Australia 2023 doc 55, São Paulo 2023 doc 67, Canada 2024 doc 63) | 3 |
| A penalty with no type of its own | 3 |

The three penalties without a type are a Super Licence suspension for the next Competition (Italy 2024 doc 60), work of public interest (Singapore 2024 doc 15) and "1 Penalty Lap" (Great Britain 2026 doc 83), a penalty of the 2026 regulations. They are 0.16% of the decisions. A new value of `penalty_type` needs a migration; that change is left until the penalty becomes common.

**Citations.** 2,265 citations: ISC 949, F1 Sporting Regulations 928, F1 Regulations (Section B) 388. Every stored `ref` comes back unchanged from `src/common/refs.py`, and no decision cites ISC Article 15 (the fixed closing text). 159 decisions have no citation: permissions, withdrawals and other free-text decisions, deleted lap times under a double yellow, and decisions that cite only codes outside the list (Technical Regulations, Race Director's event notes, sections of the 2026 F1 Regulations other than B). Those are listed as unsupported citations in each report, as the spec says.

## 2025 against the FIA figure

The FIA reported 410 written decisions in 2025. The database has 360 published decisions, 12% fewer, and 374 with the 14 recalled ones (9% fewer). The spec allows 5% or an explained gap. It is explained only in part:

- The FIA figure does not count cars. Lap times deleted for several cars are one document: the 2025 decisions name 843 cars, and 83 of them name more than one car (568 cars between them).
- Recalled decisions were replaced by a corrected version, which is counted. Counting them as well gives 374.
- No document is missing. Every 2025 event page was read and matched, the backfill failed on no document, and every listed stewards' document is stored.

The remaining difference (about 36 to 50 decisions) is most likely in how the FIA counts. It may include decisions outside these event pages (pre-season testing, the FIA International Court of Appeal) or count multi-part decisions more than once. Where the figure of 410 comes from is not recorded in the project, so this cannot be checked.

## Links and outcomes

`document_links`: 723 `decides` (decision to its summonses), 27 `summons`, 15 `reviews`, 2 `admits_review`. After every run, each link whose target is loaded points to it.

Decisions whose outcome is not `in_force`:

| Decision | Outcome | Set by |
|---|---|---|
| Saudi Arabia 2023 doc 51 | rescinded | override (doc 53 cites the decision by content) |
| United States 2024 doc 75 | amended | rules |
| Australia 2025 doc 43 | rescinded | rules |
| Netherlands 2025 doc 45 | rescinded | rules |
| Monaco 2026 docs 73 and 75 | rescinded | override (doc 99) |

No review is unread. Austria 2023 doc 57 links to Canada 2023 doc 58.

## Overrides

Hand-checked entries, each with a one-line reason in its file:

- `config/outcome_overrides.json`: Saudi Arabia 2023 doc 53, Monaco 2026 doc 99.
- `config/decision_overrides.json`: Austria 2024 doc 64, whose FIA document has its three fields shifted (Fact holds the breach, Infringement the 5-second penalty, Decision the speeding).

## Runs

32 runs: 8 backfills that succeeded, 22 reparses, and 2 runs marked `failed` (run 4: the Mac slept during the run; run 8: interrupted, then resumed by run 9). Each season was loaded by one backfill (runs 5, 9, 12, 18 and 24, plus the Monaco 2026 and Austria 2023 pilots, runs 1 and 3), then reparsed after each fix. Run 32 was the second backfill of the whole window (2022-01-01 to 2026-12-31).

## Second backfill

Run 32 (2026-12-20, 21 minutes) read every event page of 2022 to 2026 again. It found 3,919 titles to skip and downloaded one document: Netherlands 2023 "Additional Intermediate Tyres", which run 9 had missed on a network error. It is stored as `unknown`, because it is a notice about tyres, not a stewards' document. Nothing else was downloaded or changed: no failure, no unmatched event, no unread review, no unresolved link, and the counts of decisions, kinds and penalties are the same as before the run.

## Known gaps

None of the spec's checks is open. The `other` share above 3% is accepted, and the 2025 count is explained only in part (both above).
