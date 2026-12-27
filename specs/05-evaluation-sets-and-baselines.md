# SPEC 05 — Automatic evaluation sets and baselines

> **Status:** Approved
> **Depends on:** SPEC 01 (schema and roles), SPEC 02 (decision ingestion), SPEC 03 (regulations and citation resolution), SPEC 04 (chunks, embeddings and index)
> **Backlog:** E6, tasks E6.1 to E6.8
> **Date:** 2026-12-27
> **Objective:** Build the golden and precedent sets from the decisions already loaded, and measure naive RAG, four ways of chunking and long context on them, with every run logged in MLflow.

## Scope

**In:**

- **New modules in `src/eval/`**
  - `golden.py`: one question per decision whose citations are all `exact`. The question is `Fact` + `Reason` without article references; the answer is its `Infringement` articles, in the version in force on the event date.
  - `precedents.py`: for each decision, the others that cite the same article and have the same penalty type, before or after it. The source is excluded, and decisions with no precedent are left out.
  - `split.py`: the last 8 events of 2026 (Bahrain to Abu Dhabi) are held out; the rest is for tuning.
  - `metrics.py`: recall@k, capped recall@k, MRR, nDCG@k, exact match, and recall within a budget of 2,000 tokens of retrieved text.
  - `long_context.py`: the regulation in force, or the decisions of 2026, in the prompt; the model returns a ranked list of ids.
  - `tracking.py`: logs each run in MLflow.
  - `run.py`: the commands `sets`, `chunking`, `naive` and `long-context`.
- **Fixed-size chunks** in `src/index/`: each regulation issue is cut as one text, across its articles; each decision is cut on its own. 2,000 characters, with an overlap of 0 or 300.
- **Chunking comparison**, run locally with exact search: `fixed`, `fixed` with overlap, `structure`, and `structure` without its header.
- **Naive RAG**: `src/retrieval/vector.py`, a LangChain `BaseRetriever` over our SQL that connects as `rag_reader`. It uses the best `fixed`, the only new variant loaded into Supabase.
- **Long context** with Claude Sonnet 5.6: 50 questions per set, from the tuning part of 2026 and three issues of Section B, after a pilot of 5. Naive RAG is also measured on the same questions.
- Migration `0009`: lets a `fixed` chunk point to several articles.
- `config/eval.json`: values of k, budget, held-out events, sample, model, prices and spending cap.
- `eval/`: ids and expected answers of both sets, without FIA text.
- `langchain-core`, `langchain-anthropic` and `mlflow` as dependencies.
- `docs/e6_baselines.md`: results, checks and known limits.

**Out of scope (for future specs):**

- Generated answers and any judge of their quality (E8). Here every system returns ranked sources.
- Full-text search in a retriever, fusion, version filter and reranker (E7).
- Other embedding models, and moving the vectors to `halfvec` (E7.4).
- Hand-made question sets (E8).
- Matching precedents across the 2026 renumbering, such as `34.14a` and `B1.6.2a` (E9).
- Long context over several seasons, or over the whole set.
- Noise measurement, tolerances and the CI gate (E12), and the evaluation snapshot (E2.8).
- Fixes to the regulations parser.

## Data model

**Migration `0009_fixed_chunks.sql`**

```
chunks
    issue_id  bigint references regulation_issues on delete cascade   -- new
    exactly one of article_id, decision_id and issue_id is set
    issue_id is allowed only when chunking = 'fixed'
    unique (article_id, decision_id, issue_id, chunking, chunk_index)

chunk_articles                                                        -- new
    chunk_id    references chunks on delete cascade
    article_id  references articles on delete cascade
    primary key (chunk_id, article_id)
    row level security; SELECT for rag_reader
```

| Chunk | Source | Articles it covers |
| --- | --- | --- |
| `structure`, article | `article_id` | that one |
| `fixed`, regulation | `issue_id` | every one it overlaps, in `chunk_articles` |
| both, decision | `decision_id` | none |

- The text of an issue is its articles in reading order, each with its reference and title. A `fixed` chunk has an empty `context_header`.
- A cut falls at the last space before the limit. Decisions over 2,000 characters are also cut.

**Evaluation sets**, one JSON object per line, committed:

```json
// eval/golden.jsonl
{"decision_id": 1234, "split": "tuning", "question_sha256": "…",
 "expected": [{"code": "F1_REGULATIONS", "ref": "B1.6.2a", "from": "2026-04-28"}]}
// eval/precedents.jsonl
{"decision_id": 1234, "split": "tuning", "question_sha256": "…", "relevant": [871, 902]}
// eval/long_context_sample.json
{"seed": 2026, "golden": [1234], "precedents": [1234]}
```

- `split` is `tuning` or `held_out`. An expected article is a version: `from` is the day it came into force.
- The question is rebuilt from the database. If its hash differs, the run stops and asks for `sets` to be run again.
- Of several questions with the same text, only the earliest decision is kept.

**Hits**

| Metric | A result is right when |
| --- | --- |
| Golden, `strict` (main) | it covers the expected version |
| Golden, `any_version` | it covers any version of the same `(code, ref)` |
| Precedent | it is one of the relevant decisions; the source is removed first |

- Several chunks of one decision count once, at their best position.
- Every metric has two averages: per question, and per cited article. The precedent set is also reported per season.
- Every average has a 95 % confidence interval.
- The golden set searches only regulations, and the precedent set only decisions.

**Local files**, not committed: `data/eval/<variant>/` has the chunks and vectors of `fixed`, `fixed_overlap`, `structure` and `structure_no_header`. `data/eval/queries/` keeps the vector of each question, so it is paid once.

**`config/eval.json`**

```json
{
  "k": [5, 10, 20],
  "main_k": 10,
  "token_budget": 2000,
  "held_out_from": "2026-10-04",
  "long_context": {
    "model": "claude-sonnet-5-6",
    "effort": "medium",
    "issues": ["06", "07", "08"],
    "questions_per_set": 50,
    "pilot_questions": 5,
    "max_results": 10,
    "usd_per_million": {"input": 2.0, "cache_write": 2.5, "cache_read": 0.1, "output": 10.0},
    "max_usd": 6.0
  }
}
```

`config/index.json` gains `"fixed": {"chars": 2000, "overlap": 0}`. The comparison sets the final overlap. Long context returns at most 10 sources, so it has no metrics at k = 20.

**MLflow**, experiment `f1-rag-baselines`, one run per system and set:

- Parameters: system, set, split, number of questions, chunking, size, overlap, embedding model, LLM, prompt version and git commit.
- Metrics: those above, latency p50 and p95, tokens and cost.
- Artifact: the results of each question, by id, without FIA text.

## Implementation plan

Each step ends with the tests passing and can be committed on its own.

1. **Project documents.** With the `DECISIONS.md` lines already recorded, bring the architecture document, `docs/database.md` and E6 of `BACKLOG.md` in line with them.
2. **Configuration and dependencies.** `config/eval.json`, `fixed` in `config/index.json`, their pydantic models, and `langchain-core`, `langchain-anthropic` and `mlflow`. Tests: both files load, and a typo in a key fails.
3. **Metrics.** `metrics.py`. Tests with values worked out by hand: each metric, both averages, the confidence interval, the token budget, and a decision that appears in several chunks.
4. **Golden set.** `golden.py`. Tests: no `Article` token or reference remains in a question, and a decision with an `uncertain` citation is left out.
5. **Precedent set.** `precedents.py`. Tests: the source is never relevant to itself, and a decision with no precedent is left out.
6. **Split and command `sets`.** Writes the files of `eval/`. Tests: no held-out event is in tuning, repeated questions are kept once, and a second run gives the same files.
7. **Read 20 questions of each set by hand** against their decisions, and fix or record every problem.
8. **Fixed-size chunker.** Tests: size and overlap are respected, no word is cut, and each chunk lists exactly the articles it overlaps.
9. **Migration `0009`.** Database tests: a chunk with two sources is rejected, `rag_reader` reads `chunk_articles`, `build` still changes nothing in `structure`, and earlier tests pass.
10. **Command `chunking`.** Builds the four variants in `data/eval/` and compares them with exact search. Shows the cost first, and embeds only with `--yes`.
11. **MLflow.** `tracking.py` logs each run. Test with a local folder instead of the server: no FIA text is logged.
12. **Run the comparison** on the tuning split, and choose the `fixed` overlap by recall within the token budget.
13. **Load the best `fixed`.** Apply `0009` to Supabase, extend `build` to load it, and check the size with `sizes`.
14. **Naive RAG.** `src/retrieval/vector.py` as `rag_reader`, with `ef_search = 400`, and the command `naive`. Tests: only `fixed` chunks come back, always k of them, and the results match exact search on 100 questions at 98 % or more.
15. **Long context.** `long_context.py` with a structured list of ids, prompt caching and the spending cap. Tests with a fake client: unknown ids count as wrong results and are reported, the cap stops the run, and a second run continues where it stopped.
16. **Pilot of 5 questions.** Compare real tokens and cost with the estimate. The full run waits for the owner's approval.
17. **Full long-context run**, with naive RAG measured on the same questions.
18. **Held-out run.** Once every setting is final, measure the chosen naive RAG on the held-out split, once.
19. **Close.** `docs/e6_baselines.md`, the commands and results in `README.md`, and E6.1 to E6.8 in `BACKLOG.md`.

## Acceptance criteria

**Sets**

- [ ] Every golden question comes from a decision whose citations are all `exact`, and every expected version was in force on the event date.
- [ ] No question contains the word `Article` or the reference of an article (test over the whole set).
- [ ] No decision is in its own `relevant` list, and no list is empty.
- [ ] Every event from 2026-10-04 on is `held_out`, and every earlier one is `tuning`.
- [ ] No two questions of a set have the same text.
- [ ] A second `sets` run leaves the files of `eval/` identical.
- [ ] 20 questions of each set were read by hand, and every problem is fixed or recorded.

**Metrics**

- [ ] Every metric has a test with a value worked out by hand.
- [ ] Every result is reported per question and per cited article, with its confidence interval. The golden set is also reported as `strict` and `any_version`, and the precedent set per season.

**Chunking comparison**

- [ ] The four variants are measured on the same questions, with the same model and exact search.
- [ ] Every regulation issue is covered: joining its `fixed` chunks without overlap gives back its text.
- [ ] `docs/e6_baselines.md` has the size, overlap, number of chunks and metrics of each variant, and names the `fixed` chosen and why.

**Naive RAG**

- [ ] The retriever connects as `rag_reader`, returns only `fixed` chunks, and always returns k of them.
- [ ] It agrees with exact search on at least 98 % of the first 10 results, over 100 questions.
- [ ] A second `build --yes` changes nothing, and the `structure` chunks and vectors are the same as before `0009`.
- [ ] The database stays under 400 MB.

**Long context**

- [ ] The pilot ran first, and its real cost is next to the estimate in `docs/e6_baselines.md`.
- [ ] 50 questions of each set have a result, or the report says how many are missing and why.
- [ ] Naive RAG is measured on the same questions, with only precedents of 2026 counted for both.
- [ ] Ids the model invents count as wrong results, and their number is reported.
- [ ] The total cost is under the cap of `config/eval.json`.

**Tracking**

- [ ] Each system and set has a run in MLflow with the parameters and metrics of the data model.
- [ ] The held-out split has one recorded run of naive RAG, made after the last change of settings.

**Safety**

- [ ] No command calls a paid API without `--yes`, and each one shows the estimated cost first.
- [ ] No test touches the network, and `uv run pytest` passes without Docker or API keys, with the database tests skipped.
- [ ] No FIA text is committed or logged in MLflow, outside short quotes in `docs/e6_baselines.md`.

## Decisions

**Scope**

- **Yes:** one spec for all of E6. It closes with one result: the first two systems measured on the same questions. **No:** a separate spec for long context, although it is the only part that needs an LLM.
- **Yes:** ranked sources as the output of every system. **No:** generated answers, which cannot be scored before the judge of E8.
- **No:** `halfvec` now. The database stays near 300 MB, and it is needed only when E7.4 adds other models.

**Sets**

- **Yes:** only decisions whose citations are all `exact`. **No:** ignoring the doubtful citations of a decision, which would count a right answer as wrong.
- **Yes:** two golden metrics, `strict` and `any_version`. Their difference shows what the version filter of E7.2 can gain.
- **Yes:** precedents before and after the decision. The set measures similarity. **No:** only earlier ones, which leaves 2022 almost without labels.
- **Yes:** the last 8 events of 2026 as held-out. They are the most recent, and 2026 keeps 327 decisions for tuning with the new numbering.
- **Yes:** repeated questions removed, and averages per question and per article. One article appears in 279 questions and would hide the rest.
- **Yes:** only ids in `eval/`. **No:** the questions, which are FIA text.

**Metrics**

- **Yes:** nDCG@10 as the main precedent metric, and recall@k divided by `min(k, relevant)`. With 315 relevant decisions, a perfect recall@10 would be 3 %.
- **Yes:** the `fixed` is chosen by `strict` recall within 2,000 tokens. **No:** by recall@k alone, which favours chunks that cover more articles.

**Chunks**

- **Yes:** `fixed` chunks cut across articles. Half of the articles have under 182 characters, so cutting inside them would give almost the same chunks as `structure`.
- **Yes:** the comparison runs locally with exact search. The four variants do not fit together in the 500 MB, and an approximate index would add its own errors.
- **No:** more sizes or overlaps. Two are enough for a baseline.

**Long context**

- **Yes:** Claude Sonnet 5.6, 50 questions per set and three issues, about 4 USD. **No:** Claude Opus 5.6 with 100 questions, about four times the cost. **No:** Claude Haiku 5.5: a bad result would not say whether the method or the model failed.
- **Yes:** invented ids count as wrong results. **No:** dropping them, which would hide a fault of the system.

## Risks

| Risk | Mitigation |
| --- | --- |
| `Fact` and `Reason` name the infringement in words, so the golden set is easier than a real question | Recorded as a limit: the set detects regressions and compares systems, and does not prove quality |
| Removing the references leaves broken sentences, or misses an unusual spelling | A test over the whole set, and 20 questions read by hand |
| Precedent labels are weak: same article and penalty does not mean a similar case | Used only to compare systems; the hand-made sets of E8 check it |
| Equal rules with old and 2026 numbers are not counted as precedents | Recorded as a limit until E9; results are also given per season |
| Near copies of the same text in several issues fill the results of `fixed` | Expected in naive RAG; `any_version` and the token budget show its effect |
| The approximate index misses chunks now that it holds both chunkings | `ef_search = 400`, iterative scan, and the check against exact search |
| Migration `0009` breaks the index already loaded | Database tests first; the `structure` chunks are compared before and after |
| Long context costs more than estimated, or the cache is not used | Pilot of 5 questions, a spending cap, and cached tokens reported in every run |
| `langchain-anthropic` does not support Claude Sonnet 5.6 yet | Checked in the pilot; the version is pinned, and the model is configuration |
| 50 questions give a wide margin of error | The report gives a confidence interval, and does not call a small difference a win |
| A new parse or ingestion changes the questions or the answers | The hash of each question stops the run; `sets` rebuilds them and the change is visible in git |
| The held-out split is looked at while tuning | Commands use `tuning` by default; `held_out` needs an explicit option and is logged |

## What is **not** in this spec

- Generated answers and their judge (E8), and hand-made question sets (E8).
- Full-text retriever, fusion, version filter and reranker (E7).
- Other embedding models and `halfvec` (E7.4).
- Precedents matched across the 2026 renumbering (E9).
- Noise measurement and the CI gate (E12), and the evaluation snapshot (E2.8).
- Fixes to the regulations parser.

Each one of those goes in its own spec.
