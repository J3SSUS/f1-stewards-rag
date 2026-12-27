# F1 Stewards RAG: scope and architecture

_Last updated: 2026-12-27_

## Summary and decisions

A question-answering system over the official FIA documents that govern Formula 1: the regulations (versioned by season and by issue within a season), the International Sporting Code and the stewards' decisions of every event. It answers questions about what a rule says, how it changed, how often it was applied and which past cases resemble a given incident, and every answer cites the exact article version or decision it rests on. It is built and evaluated the way a regulatory or compliance RAG would be in a company: an owned ingestion pipeline, versioned sources, mandatory citations, an evaluation set with ground truth and a quality gate on every change.

![Architecture overview](../diagrams/architecture-overview.svg)

Closed decisions:

- **Corpus built from the source, not from a dataset.** An idempotent ingestion pipeline downloads the PDFs from fia.com, parses them by structure and keeps every version. No ready-made dataset exists.
- **English only.** Corpus, questions, answers and evaluation sets are in English. This keeps hybrid search whole: full-text search matches exact terms only, so a question in another language would lose its lexical half.
- **Two kinds of data, two kinds of retrieval.** Stewards' decisions follow a fixed template, so their fields go to relational tables and aggregate questions are answered with SQL. Free text (regulation articles, the `Fact` and `Reason` of decisions, guidelines) is retrieved with hybrid search.
- **No LLM-extracted GraphRAG.** The graph already exists in the data: decision → cited article → article version → season, and summons → decision → right of review. It is stored as relations in Postgres and used to expand context.
- **Agentic RAG is the target system.** An agent built with LangGraph runs a tool-calling loop: it decides what to retrieve, reads what came back, follows citations and versions across several hops, and answers only when the evidence covers every claim. Simpler systems (long-context, naive RAG, hybrid RAG) are built first as baselines, and the README shows per question type where the agent gains and what it costs.
- **One store: Supabase** (managed Postgres with `pgvector` and full-text search). Relational tables, vectors and the SQL tool live in the same database, with transactions across them. No separate vector database.
- **Backfill local, updates on demand.** The same ingestion pipeline runs locally over the history (2022 to today) and, a few times, as a GitHub Action started by hand. There is no schedule: the project is not meant to run forever, and nothing consumes tokens unless it is started on purpose.
- **Public demo with an LLM switch.** The page and the API are published on free tiers. Every paid model call goes through one switch (`llm_enabled`) that is off by default; with it off the page shows recorded example answers and costs nothing. It is turned on only to show the live system.
- **Follow-up questions without sessions.** The browser keeps the recent turns of the conversation and sends them with each question; a query rewriter turns a follow-up ("and in 2025?") into a standalone question before the agent runs. The server stores no conversation, there is no login and no long-term memory: from the agent onwards every question is standalone, so the rest of the system and its evaluation are unchanged.
- **MLflow** (already used in the other portfolio projects) for traces, evaluation runs and prompt versions.
- **Provider-agnostic LLM layer.** Generation, agent and judge models are configuration; the choice is an evaluation result, not a premise.
- **Source PDFs are never committed or republished.** The repository holds code, links and derived data only.
- Out of scope: server-side sessions, user accounts and long-term memory (left for another project), Kubernetes, Airflow, fine-tuning, any judgement of whether a penalty was fair, championships other than F1, the Technical and Financial Regulations (stewards rarely cite them), appeal court rulings as a source (appeals are only detected as documents linked to the decision they concern), and general Formula 1 knowledge that is not in the FIA documents (race strategy, history, car engineering); those questions get an out-of-scope answer.

## Questions the system answers

Every question in the evaluation set carries one of these types, and every metric is reported per type.

| Type | Example | Main tool |
| --- | --- | --- |
| `rule_lookup` | What does the 2026 Sporting Regulation say about unsafe releases? | Hybrid retrieval over articles, filtered to the version in force |
| `rule_diff` | What changed in the safety car procedure between issue 06 and issue 09 of 2026? | Fetch two versions of an article and compare them |
| `cross_season` | How was "leaving the track and gaining an advantage" written in 2025 and in 2026? | Article crosswalk between numbering schemes plus retrieval |
| `aggregate` | How many 5-second penalties were given for causing a collision in 2025? | Text-to-SQL over the decisions views |
| `precedent` | Which past decisions resemble a car spinning on a wet pit exit into another car's path? | Semantic search over `Fact` + `Reason`, with filters |
| `decision_lookup` | Why was car 12 penalised in São Paulo 2026? | Decision by metadata plus the article it cites |
| `multi_hop` | Were there cases like car 12's unsafe release in São Paulo 2026 before 2026, and did the rule applied change? | Several tools in sequence: precedents → cited articles → crosswalk → version diff |
| `unanswerable` | Will the stewards penalise this move in the next race? Why is an undercut faster? | Must refuse, state the limits of the evidence, or say the question is outside the FIA documents |

The system reports which precedents are similar and how they differ. It never states whether a decision was right or consistent.

## Corpus and sources

| Source | Content | Format | Status |
| --- | --- | --- | --- |
| F1 Regulations 2026, Section A (General) and Section B (Sporting) | The rules, several issues per season. Every issue in force on at least one day of its season is loaded | PDF | Format verified on Section B 2026; to load in E4 |
| Sporting Regulations 2022–2025 | Older rules, with the earlier numbering (`34.14 a)`), same rule for the issues | PDF | Verified on 2025 Issue 5; to load in E4 |
| International Sporting Code 2022–2026 | The whole Code, every edition listed on fia.com. More than a third of the ISC citations point outside Appendix L, most of them to `Article 12.2.1 i)` | PDF, French and English columns | Format verified; to load in E4 |
| ISC Appendix L 2022–2026, Chapters III and IV | Driving conduct; collisions are judged under Appendix L, Chapter IV, Article 2. fia.com lists only the last edition of each year | PDF, French and English columns | Format verified on Chapter IV; to load in E4 |
| ISC Appendix H 2025 and 2026, Article 2 | The article of Appendix H that decisions cite. Not listed on fia.com before 2025 | PDF, French and English columns | Format verified on 2026; to load in E4 |
| Stewards' guidelines for driving standards and penalties, 2025 and 2026 | The penalty criteria, public since 2025 | PDF; the penalties are a table | Format verified; to load in E4 |
| Event documents: decisions, summons, offence notes, right of review | Per Grand Prix, numbered (`Document 80`) | PDF, digital text | ✅ 3 downloaded and parsed (spike) |
| FastF1 | Calendar, sessions and results, to anchor every document to an event | API | Already used in the F1 race pace project |

Size: the FIA reported 410 written decisions in 2025, so seasons 2022 to 2026 give an estimated 1,500 to 2,000 decisions, plus regulations with several issues per season.

## Frozen contracts

These contracts do not change without first recording it in `DECISIONS.md`.

| Contract | Definition |
| --- | --- |
| Document identity | `(source_url, sha256)`. A new hash on the same URL is a new version, never an overwrite. Only a recalled document (`status = recalled`) may lack both, because the FIA removed the file |
| Article identity | `(code, ref)` plus the range of issues in which a given text is in force, for example `(F1_REGULATIONS, "B1.6.2a")` or `(ISC, "Appendix L, Chapter IV, Article 2 d)")`. A bare article number is never stored without its code |
| Article version | A new `articles` row is created only when the text of an article changes. Each row carries `valid_from_issue` and `valid_to_issue`; an issue that leaves an article unchanged only extends `valid_to_issue`, so its chunk and embedding stay the same |
| Version in force | Each regulation issue has `effective_from` and `effective_to`. Questions about a date or an event resolve to the article version whose issue range covers that moment |
| Citation extraction | A decision's applied articles come only from its `Infringement` field. The fixed closing text (Article 15 of the ISC, Judicial and Disciplinary Rules) is removed and is never a citation |
| Decision outcome | A decision is not a fixed fact: a right of review or an appeal can rescind or amend it later. Every decision has an `outcome_status` (`in_force`, `amended`, `rescinded`) derived from the chain in `document_links`, and answers always state the final outcome, naming the document that changed it. A change of outcome regenerates the chunk of that decision |
| Text normalisation | Non-breaking spaces (`\xa0`) are replaced before any parsing; the raw text is kept next to the normalised one |
| Answer contract | Every claim carries at least one citation to an article version or a decision document, rendered with a link to the source PDF. No evidence above the retrieval threshold means no answer |
| Language | English only. A question in another language gets a short reply saying that the system answers in English |
| Conversation context | `/ask` accepts the question plus at most the last 3 turns (question and answer text, each truncated to a fixed length). The history comes from the browser and is treated as untrusted input: it is only used by the rewriter to resolve references, never passed to the agent or used as evidence. Citations always come from the current retrieval, never from an earlier answer. The rewritten question is shown in the UI and stored in the trace |
| Database access | The ingestion pipeline writes with the service key (local `.env`, GitHub secrets). The API never holds the service key: it uses two roles. `rag_reader` has `SELECT` on a fixed, listed set (`v_decisions`, `v_decision_citations`, `v_articles`, `v_freshness`, `chunks`, `chunk_articles`, `chunk_embeddings`, `articles`, `app_settings`, `showcase`), a statement timeout and no write privilege; text-to-SQL runs only as this role, and only on `v_decisions` and `v_decision_citations`, so read-only is enforced by the database, not by application code. `rag_writer` has `INSERT` on `feedback` and `answer_traces` and nothing else |
| Citation ids | A citation id comes from the source, `decision:<id>` or `article:<article_id>`, never from a chunk id: a regenerated chunk keeps the citations stored in `showcase` and `feedback` valid |
| LLM switch | Every paid model call (rewriter, agent, generator, judge, query embeddings, reranker if it is an API) checks `app_settings.llm_enabled` first. It is `false` by default; changing it needs no redeploy. The evaluation workflow sets an environment variable that bypasses the check; it exists nowhere else. Building the index and the local evaluation commands are the exceptions: they are run by the owner, print the estimated cost and call the API only with `--yes` |
| Evaluation split | The automatic golden and precedent sets are split by event: the most recent events (from 2026-10-04 on) are a held-out test set used only to report, never to tune. In any precedent evaluation the source decision is excluded from the results |
| Quality gate | A change is merged only if no question type drops by more than its tolerance in `config/eval_gate.json`. Tolerances come from measured noise: the champion is run several times on the same sets, and a tolerance is set above the spread observed for that metric and type. Faithfulness has the tightest tolerance |

## Data model

All tables live in Supabase (Postgres) with Row Level Security on. See the database access contract for who connects with which role.

```
events(event_id, season, name, round, event_date)                 ← FastF1
source_documents(doc_id, event_id, kind, status, title, doc_number, url, sha256,
                 published_at, fetched_at, raw_text, norm_text,
                 superseded_by)                                   ← a corrected PDF is a new row; status: published | recalled
regulation_issues(issue_id, doc_id, code, section, season, issue_no, effective_from, effective_to)
articles(article_id, code, ref, title, text, text_sha256, parent_ref,
         valid_from_issue, valid_to_issue)                        ← a new row only when the text changes
article_crosswalk(old_article_id, new_article_id, relation, confidence, validated_by)
decisions(decision_id, doc_id, event_id, doc_number, session, incident_time, fact,
          infringement, decision, reason, penalty_type, penalty_value, penalty_points,
          penalty_suspended, outcome_status, outcome_doc_id)      ← one row per decision document
decision_cars(decision_car_id, decision_id, car, driver, competitor)  ← one row per car; only competitor for a team
decision_citations(decision_id, code, ref, article_id, resolution)  ← resolved to the version in force; resolution: exact | parent | uncertain | unresolved
document_links(link_id, from_doc_id, relation, to_event_id,
               to_doc_number, to_doc_id)                          ← summons, decides, admits_review, reviews, appeals; to_doc_id is empty until that document is loaded
chunks(chunk_id, article_id, decision_id, issue_id, chunking, chunk_index,
       context_header, text, tsv tsvector)                        ← exactly one of article_id, decision_id and issue_id; chunking: structure | fixed; issue_id only with fixed
chunk_articles(chunk_id, article_id)                              ← the articles that a fixed chunk of a regulation issue covers
chunk_embeddings(chunk_id, model, embedding)                      ← one partial HNSW index per model; a model change is new rows, not a new column
ingestion_runs(run_id, mode, window_from, window_to, started_at, finished_at,
               new_docs, changed_docs, failed_docs, status)       ← one row per pipeline run
answer_traces(trace_id, question, rewritten_question, steps, sql, citations,
              tokens, latency_ms, created_at)                     ← written by rag_writer; feeds "How I found this"
feedback(feedback_id, trace_id, question, rating, comment, created_at,
         reviewed, promoted_to_eval)                              ← 👎 answers reviewed into the curated set
showcase(showcase_id, question, answer, citations, trace_ref, recorded_at)  ← shown while the LLM is off
app_settings(key, value, updated_at)                              ← llm_enabled
```

Views for `rag_reader`: `v_decisions` (decisions with event, season, cars and outcome), `v_decision_citations` (citations with their `resolution`), `v_articles` (article versions with their dates in force and the link to the issue) and `v_freshness` (newest document and last successful run), plus the read paths of the retrieval tools. `penalty_type` and `penalty_value` are normalised from the free-text `Decision` field ("5 second time penalty", "No penalty is applied", "Drive through", grid drops) by a rule-based parser with a test per pattern.

`resolution` says how far a citation can be trusted: `exact` (the cited article, in the version in force on the event date), `parent` (the cited level does not exist, so the nearest level above it is linked), `uncertain` (Appendix L or H, where the article changed that year, is new, or has no earlier edition to compare, so the date of the change is unknown) and `unresolved` (nothing to link; the only case with an empty `article_id`). The evaluation can leave out the uncertain links.

## Architecture

![Technical architecture](../diagrams/architecture.svg)

Five zones, left to right: external sources, the ingestion pipeline (one implementation run as a local backfill or as a GitHub Action started by hand), the data platform in Supabase, the query service with the agent loop, and the clients and external models. The band below holds evaluation, the CI quality gate, ingestion monitoring, tracing and configuration.

### Ingestion

1. **Events.** The calendar comes from FastF1, and its `EventName` is the canonical event name. Each FIA event name is matched to it by a normalised name (no accents, sponsors, "Formula 1" or "Grand Prix"), then by `config/event_aliases.json`. An FIA event that still does not match is skipped and reported, never created. The event of a document is the event of the page that lists it, not the first line of the PDF.
2. **Crawler.** Lists the documents of each event and the regulation issues of each season, and downloads only what is new (idempotent by URL and hash). Before downloading, each title falls in a bucket: stewards (downloaded), not stewards (classifications, timetables, entry lists…: skipped and listed in the run report) or neither (downloaded, and the text decides). It waits at least 10 s between requests (`Crawl-delay` of `robots.txt`), identifies itself with a fixed user agent without personal data, trusts the system certificates (`truststore`) and keeps the PDFs in a local cache under `data/raw/`. Recalled entries are stored without file, matched by event and title so they are not inserted twice. When it runs is described in [Backfill and incremental updates](#backfill-and-incremental-updates).
3. **Parser by document kind.** Decisions use the template fields (`No / Driver`, `Competitor`, `Time`, `Session`, `Fact`, `Infringement` or `Offence`, `Decision`, `Reason`) and the header (`Document`, `Date`, `Time`). Regulations are read with `pdfplumber`, which allows dropping struck-out text, page headers and the French column of the Code before parsing (`pypdf` returns repealed wording as if it were in force), and are split by article heading into a tree (`B1` → `B1.6` → `B1.6.2` → `B1.6.2a`). Each article holds only its own text, not that of its children. The guidelines give one article per lettered section and one per offence of the penalty table. A parser fix for regulations is rerun from the cached PDFs, because the stored text does not say what was struck out. A document kind the parser does not recognise is stored with `kind = unknown` and reported, never silently dropped. A document that fails to parse is stored with its text and `parse_error`, and the `reparse` mode rebuilds it from the database once the parser is fixed.
4. **Normaliser.** Penalty type and value (by a fixed order of severity; unmatched wording is `other` and reported), applied articles with their code, written in the canonical spelling of `src/common/refs.py` (shared with the regulations parser), and referenced document numbers (`documents 68 & 69`).
5. **Linker.** Resolves each citation to the article version in force on the event date and records how in `resolution`, links summons, decisions, right of review and appeal documents, recomputes the `outcome_status` of every decision whose chain changed, and maintains the article crosswalk. Review outcomes come from pattern rules; a review the rules cannot read has no effect until an entry in `config/outcome_overrides.json` settles it.

**Article crosswalk.** The 2026 decisions cite articles in a new scheme (`B1.6.2a`). Earlier decisions cite the previous one (`34.14 a)`), confirmed in [`e1_findings.md`](e1_findings.md). Candidate pairs between the last pre-2026 issue and the first 2026 issue are generated by title and embedding similarity, then validated by hand, with `confidence` and `validated_by` stored per pair. Only validated pairs are used to answer `cross_season` questions.

### Indexing

- **Structure-aware chunks** (`structure`). One chunk per article version, also when it is only a title, and one chunk per decision. An article over 2,000 characters is split between paragraphs, list items or definitions, never mid-sentence and without overlap. The text of a decision is `Fact` + `Reason`, plus `Decision` when there is no `Reason`. Metadata such as cars, drivers and cited articles are filters, not embedded text.
- **Fixed-size chunks**, only for the baselines. Each regulation issue is cut as one text, across its articles, and each decision is cut on its own: 2,000 characters, at the last space before the limit, with an empty header. The overlap (0 or 300 characters) is chosen by the chunking comparison of E6. `chunk_articles` lists the articles that each regulation chunk covers.
- **Context header per chunk.** Each `structure` chunk is embedded with a short header so that it keeps its meaning out of context. For an article: code, date its version came into force, reference, titles of its ancestors, own title and the opening text of its parent (about 200 characters). Ancestors and parent are the versions in force on that date, so a later change in them does not change the chunk. The end date is not in the header, because an unchanged article must keep its chunk; it is filtered in SQL. For a decision: event, season, session, penalty and outcome.
- **English embeddings.** The first model is `text-embedding-3-small` (1,536 dimensions); the final one is chosen by the retrieval evaluation among that model, `voyage-4` and `Qwen3-Embedding-0.6B`. The shortlist looks at English retrieval quality, at most 2,000 dimensions (the limit of a normal HNSW index), cost, and an API for the queries of the demo; the open model still needs a host that serves it. The serving host is a free tier with little memory, so query-time embeddings and the reranker are expected to be API calls, behind the LLM switch; the same embedding model is used for indexing.
- **Full-text index** (`tsvector`, English configuration) on the same chunks for exact terms such as car numbers and "drive through". The English parser keeps `B1.6.2a` whole but splits `34.14a`, `Article 2 d)` and `B1.6.2(a)`, so the full-text retriever also matches the normalised `(code, ref)` exactly; checked with `ts_debug`.
- **Filtered vector search.** An HNSW index filters after it searches, so a season or version-in-force filter could return fewer than k rows. Vector queries set `hnsw.iterative_scan` (or run an exact scan, which is fast at this size), and a test requires k results under the filter. They also set `hnsw.ef_search = 400`: with the default of 40 the index misses the nearest chunks of some questions.

### Query

- **Retrievers.** All search goes through LangChain's retriever interface. A vector retriever and a full-text retriever are custom `BaseRetriever` classes that run our own SQL on `chunks` as `rag_reader`, with the metadata and version-in-force filters applied in the query. `EnsembleRetriever` fuses them with reciprocal rank fusion and `ContextualCompressionRetriever` applies the reranker. If either class is not available in the pinned LangChain version, the fusion is written inside a `BaseRetriever` of our own. Naive RAG uses the vector retriever alone on its own index; hybrid RAG and the agent tools use the full chain. Query embeddings and an API reranker still check the LLM switch.
- **Query rewriter.** Runs only when the request carries history. One short model call receives the history and the new question and returns a standalone question, or the same question unchanged when it already stands alone. It resolves references ("that case", "the same rule", "and in 2025?") and adds nothing that is not in the history. Its output is what the agent receives.
- **Agent.** A LangGraph state graph, with models called through LangChain chat model integrations. The nodes are explicit (decide, run tools, evidence check, generate, verify citations, refuse) and the state carries the question, the evidence, the step count and the tokens used, so that every step is visible in the trace. Search tools call the LangChain retrievers described below; the other tools are plain queries. No checkpointer is used: each question is a new run. At each step the agent reads the question and the evidence gathered so far, and either calls a tool (with a reformulated query when the last results were weak) or stops. A typical `multi_hop` run: `find_precedents` → read the articles the precedents cite → `get_crosswalk` from the old numbering to the 2026 one → `get_article_versions` to compare the texts → answer.
- **Stop conditions.** The agent stops when every claim it intends to make has supporting evidence, or when it reaches the step limit (`max_steps`) or the token budget in `config/agent.json`. Both limits are checked by the graph's conditional edges, which route to the refusal; LangGraph's recursion limit is only a second guard. Reaching a limit without enough evidence produces a refusal that says what was found, never a guess.
- **Evidence check.** Before generating, the agent lists the claims of the planned answer and the evidence item behind each one. A claim without evidence triggers another tool call or is dropped.
- **Tools.**
  - `search_articles(query, season?, date?, code?)`: the hybrid retriever (vector + full text, fused with reciprocal rank fusion), filtered to the version in force, then reranked (an API reranker or a cross-encoder, chosen by evaluation).
  - `query_decisions(sql)`: SQL generated by the agent and executed as `rag_reader` on `v_decisions` and `v_decision_citations`, with a row limit and the role's statement timeout. The generated SQL is shown in the answer.
  - `find_precedents(description, filters?)`: the vector retriever over decision chunks, returning the decisions with their penalties and final outcome.
  - `get_article_versions(ref, code, seasons|issues)`: exact fetch of two or more versions plus a text diff.
  - `get_crosswalk(ref, code, season)`: validated equivalents of an article in the other numbering scheme, with their confidence.
- **Graph expansion.** Tool results that are decisions come back with the article version they cite, so the agent sees the rule next to the case without an extra call. The working evidence is ordered by version and date.
- **Generator.** Writes the answer with inline citations to chunk identifiers, rendered as links to the source PDFs.
- **Citation verifier.** Checks that every cited identifier was in the context and that the quoted text appears in it. A failed check removes the claim or turns the answer into a refusal.

## Backfill and incremental updates

One pipeline (`src/ingestion/run.py`) with two modes, plus `reparse`, which rebuilds decisions from the stored text without calling fia.com and keeps their ids. All write to the same Supabase project and are idempotent: running either one twice changes nothing.

| Mode | Where | Command | Scope |
| --- | --- | --- | --- |
| Backfill | Local machine | `python -m src.ingestion.run backfill --from 2022-01-01 --to 2026-12-31` | Every event and regulation issue in the range. Resuming is running it again: stored URLs are not downloaded, so a rerun only repeats the event pages |
| Incremental | GitHub Action, manual dispatch only (no schedule), run a few times to show the update path | `python -m src.ingestion.run incremental --window 30d` | Events whose date falls in the last 30 days, plus the regulations page |

**Why a 30-day window and not only the last event.** Documents of an event keep arriving after the weekend: a right of review can come days or weeks later, and an appeal later still (Monaco 2026: penalties rescinded on review, then partly set aside on appeal). Each run revisits every recent event, not only the newest.

**What a run does**

1. **Detect.** List the documents of each event in the window and the regulation issues of the season; compare URL and hash with `source_documents`. Nothing new ends the run with an `ingestion_runs` row and no other change.
2. **New document.** Parse, normalise, link, chunk, embed and upsert, inside one transaction per document.
3. **Same URL, new hash** (the FIA corrected a PDF). Insert the new version, point `superseded_by` from the old one, and replace its chunks.
4. **New regulation issue.** Close the previous issue (`effective_to`) and compare every article with its current version by `text_sha256`. An unchanged article only extends `valid_to_issue`; a changed or new article gets a new row, a new chunk and a new embedding.
5. **Late documents.** A right of review or an appeal updates `document_links`, recomputes `outcome_status` of the decision it refers to and regenerates that decision's chunk, whose header carries the outcome.
6. **Unknown template.** The document is stored with `kind = unknown`, counted in `failed_docs` and listed in the run summary. It is never dropped silently.
7. **Evaluate the new data.** New decisions join the automatic golden set as held-out questions, and retrieval metrics on them are logged per run.

**Changing the embedding model.** Vectors of two models are not comparable, so every row of `chunk_embeddings` stores its `model`. A change builds a full second set of embeddings in parallel, runs the evaluation on it and switches the active model in one configuration change, the same way the `@champion` alias switches a model in MLflow. The old vectors are deleted after the switch.

**Freshness.** Every answer states the newest document ingested (event, document number and ingestion date), read from `ingestion_runs`.

**Secrets.** The GitHub Action reads the Supabase URL and service key and the model provider keys from repository secrets. A failed run leaves no partial state, because every document is one transaction, and the next run retries it.

## Evaluation

The evaluation is the centre of the project, and every result is reported per question type. Hand-made sets start small (5 to 8 questions per type) and grow with feedback.

**Datasets**

| Set | How it is built | Measures |
| --- | --- | --- |
| Automatic golden set | From each decision whose citations are all `exact`: question = `Fact` + `Reason` with article references removed; expected = the articles of `Infringement`, as `(code, ref)` resolved to the version in force on the event date; only regulations are searched. Two hits are reported: `strict` (the expected version) and `any_version` (any version of the same `(code, ref)`) | Retrieval of the applied rule (recall@k, MRR). The difference between the two hits is what the version filter can gain. A regression signal, not a claim of quality: `Fact` often names the infringement in words, so absolute recall is optimistic |
| Precedent set (weak labels) | For each decision, the other decisions that cite the same article and received the same penalty type are marked relevant, before or after it; the source decision is excluded, decisions with no precedent are left out, and only decisions are searched | Precedent retrieval (nDCG@k first, and recall@k divided by `min(k, relevant)`) without hand labels |
| Curated set | Questions written by hand, with expected sources and a reference answer | End-to-end answer quality |
| Aggregate set | Questions with an exact answer computed by SQL on the views | Exact match on numbers |
| Multi-hop set | Questions written by hand that need two or more tools in sequence, with the expected sources of every hop | Whether the agent reaches every hop and cites it |
| Unanswerable set | Questions with no answer in the corpus, about the future, or about general F1 knowledge outside the FIA documents | Correct refusal rate |
| Conversation set | Short dialogues written by hand: a first question, its answer and a follow-up, with the expected standalone rewrite | Rewrite accuracy (judged against the expected rewrite) and, for questions that already stand alone, that the rewriter leaves them unchanged. The agent is then evaluated on the rewrite like any other question |
| Feedback set | Answers marked 👎 in the UI, reviewed and promoted to the curated set | Regressions found in use |

**Metrics**

- Retrieval: recall@k (also divided by `min(k, relevant)`), MRR, nDCG@k and recall within 2,000 tokens of retrieved text, averaged per question and per cited article, with 95 % confidence intervals; with and without the reranker.
- Answer: faithfulness (every claim supported by the cited context), answer correctness against the reference, citation precision, refusal precision and recall.
- Agent: steps per question, correct tool choice (against the expected tools of the curated and multi-hop sets), hop coverage on the multi-hop set, and the share of runs that end by hitting a limit instead of by sufficient evidence.
- Operation: latency p50/p95, tokens and cost per question.

**LLM-as-judge.** The judge is calibrated against answers labelled by hand (about 50 to start). Agreement with those labels is reported, and the judge is not used for a metric where agreement is low.

**Systems compared on the same sets**

1. Long-context: no retrieval. For rule questions, the full regulation issue in force goes in the prompt; for decision questions (`aggregate`, `precedent`, `decision_lookup`), the decisions of the season in question go in the prompt. Types that need several seasons are reported as not applicable. On the automatic sets it returns a ranked list of sources and runs on 50 questions per set, from three 2026 issues of Section B and, for precedents, only the decisions of 2026, to keep its cost low; naive RAG is also measured on the same questions.
2. Naive RAG: fixed-size chunks (the best `fixed` of the chunking comparison), vector search only.
3. Hybrid RAG: structure-aware chunks, hybrid search, reranker, version filter.
4. Agentic: hybrid RAG inside the agent loop with all the tools.

The result is a table of quality, cost and latency per question type and system: where the agent gains (expected: `multi_hop`, `cross_season`, `aggregate`) and where a single retrieval is enough. It is the main result of the README.

**Gate in CI.** A GitHub Action runs the evaluation (golden, precedent and curated sets) on pull requests that change prompts, retrieval, tools, agent or model configuration, and on manual dispatch; other pull requests run only the unit tests. It runs against a frozen corpus snapshot, a separate `eval_snapshot` schema in Supabase restored from a dump, so new ingestions never move the baseline. Results are compared with `eval/champion_metrics.json` using the tolerances of the quality gate contract. MLflow runs locally, so CI does not depend on it; a merged change that becomes the new champion updates that file in the same pull request. The held-out set runs only for releases.

## Serving and operations

- **API:** FastAPI with `/ask` (question and recent turns; returns the answer, citations, the rewritten question and a trace id), `/feedback` and `/health`, deployed on a free-tier container host (to choose). It reads Supabase as `rag_reader`, writes feedback and `answer_traces` as `rag_writer`, applies a rate limit per client and checks the LLM switch on every request.
- **UI:** a static page (GitHub Pages, as in the F1 race pace project), not a chat window: the evidence is the point, so it gets as much space as the answer.
  - A question box with example questions as buttons, and the freshness of the data ("data up to São Paulo 2026, document 85").
  - The answer with numbered citations; next to it, a sources panel with each document or article, its version, its final outcome for decisions, and a link to the PDF.
  - Collapsible "How I found this" (the agent's steps, from `answer_traces`) and "SQL used" when there was a query.
  - When a follow-up was rewritten, the line "Understood as: …" above the answer, so the user can see and correct the interpretation.
  - The conversation stays in the browser tab (the last turns are sent with the next question); a "New conversation" button clears it. Nothing is stored on the server except feedback and traces.
  - 👍/👎 per answer.
  - With the LLM switch off: a "live demo paused" notice and the recorded answers of `showcase` in the same layout.
- **LLM switch:** `app_settings.llm_enabled`, changed from the Supabase dashboard. A spending limit is also set in the model provider's console, as a second guard.
- **Showcase:** a set of representative questions is answered while the switch is on, reviewed, and stored in `showcase` with their citations, so the page is useful while the switch is off. The README also links a short recorded demo.
- **Tracing:** in production each question writes one `answer_traces` row; MLflow traces per question in local and evaluation runs, one span per graph node (MLflow's LangChain/LangGraph autologging; tool chosen and its arguments, results, evidence check), plus prompt version, tokens, cost and latency.
- **Prompt versions:** prompts live in the MLflow prompt registry and every evaluation run records which versions it used.
- **Freshness:** each answer states the date of the newest document ingested.
- **Runtime:** Supabase in the cloud for data and vectors; the API on a free-tier host; the UI on GitHub Pages; MLflow and development runs locally with `docker compose`.

## Repository layout

```
docs/         this document, eval report
diagrams/     architecture.svg (detailed), architecture-overview.svg and its generator
src/
  ingestion/  crawler, parsers by document kind, normaliser, linker
  index/      chunker, embedder, index build
  retrieval/  LangChain retrievers (vector, full text, hybrid), reranker, filters, graph expansion
  tools/      search_articles, query_decisions, find_precedents, get_article_versions, get_crosswalk
  agent/      query rewriter, LangGraph graph (state, nodes, edges), stop conditions, evidence check, generation
  eval/       dataset builders, metrics, judge, gate
  api/        FastAPI app, rate limit, LLM switch
site/         static UI for GitHub Pages
scripts/      spikes and one-off utilities
config/       models, retrieval parameters, agent limits, eval gate tolerances
eval/         curated questions, champion_metrics.json (data snapshots stay out of git)
supabase/     migrations (schema, pgvector, RLS, rag_reader role and views, eval_snapshot)
.github/workflows/  ingestion (manual dispatch), eval gate (relevant pull requests, manual dispatch), pages
tests/
docker-compose.yml
DECISIONS.md
```

## Build order and definition of done

**MVP:** steps 0 to 6, 8, 9, 11 and 12. Step 7 (crosswalk), 8b (follow-ups) and 10 (incremental updates) are phase 2: they stay in the design, but the core result, the comparison of four systems per question type, does not depend on them.

| Step | Done when |
| --- | --- |
| 0. Supabase schema | Migrations create every table, `pgvector`, the full-text index, RLS, the `rag_reader` role and its views |
| 1. Verify numbering and older templates | Decisions from 2023–2025 are downloaded and parsed, and it is known whether they cite a different numbering scheme |
| 2. Ingestion of decisions | The local backfill has every decision from 2022 to today in `decisions`, with penalty, citations and `outcome_status`, and a report of documents that failed to parse |
| 3. Ingestion of regulations | Every in-scope issue of the Sporting Regulations 2022–2025, Sections A and B of 2026, the International Sporting Code with its parts of Appendices L and H, and the guidelines is split into article versions with their issue ranges |
| 4. Golden set, precedent set and baselines | Both automatic sets exist and long-context and naive RAG have a recorded run |
| 5. Hybrid RAG | Hybrid search with reranker and version filter beats naive RAG on retrieval for `rule_lookup` and `precedent` |
| 6. Hand-made sets | Curated, aggregate, multi-hop and unanswerable sets have 5 to 8 questions per type, and the judge has measured agreement |
| 7. Crosswalk | Validated pairs exist for the articles cited most often (only if step 1 confirmed a numbering change) |
| 8. Tools and agent | The agent has a run on every set, `cross_season` and `multi_hop` are evaluated, and the comparison table is complete |
| 8b. Follow-up questions | The rewriter runs on requests with history, the conversation set has a recorded run, and standalone questions pass through unchanged |
| 9. Noise and gate | The champion is run several times, tolerances are set from the observed spread, and a pull request runs the gate against the snapshot |
| 10. Incremental updates | A manual run of the GitHub Action ingests the documents of a new event, a second run with nothing new changes nothing, and a late right of review updates the outcome and the chunk of its decision |
| 11. Deploy | The API runs on the free host as `rag_reader`, the page is on GitHub Pages, the switch turns paid calls on and off without a redeploy, and `showcase` is filled |
| 12. README | Problem, architecture, comparison table, examples with citations, recorded demo, what went wrong |

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Terms of use of fia.com restrict automated access or reuse | Read them before step 1. Personal, non-commercial use; PDFs stay local and only links are published. Read on 2026-12-13 (see [`e1_findings.md`](e1_findings.md)): answers quote short passages with their reference, and content is removed if the FIA asks |
| Bot protection (fia.com is behind Cloudflare) | Low request rate, runs started by hand, cache by hash. A block stops ingestion of new events but not the project |
| Older documents with another template or numbering | Step 1 checks them first; parser per document kind and season, with a report of unparsed documents |
| Regulation PDFs with tables, footnotes and change marks (`pypdf` also returns struck-out, repealed text) | Drop struck-out text and normalise ligatures before hashing; parse by heading; tables kept as text blocks; automatic checks on every issue (order, gaps, leftover headers) and a manual check of about 100 articles |
| Leakage in the golden set (the question names the article) | Article references are removed from `Fact` and `Reason`, a test asserts no `Article` token remains, and only regulations are searched |
| Judge that does not agree with a human | Calibration set; metrics with low agreement are not reported |
| Answers that sound authoritative on fairness | Answer contract: similar cases and differences, never a verdict; tested in the unanswerable set |
| Cost of the long-context baseline | Run it on the evaluation sets only, never in serving |
| Token spend from the public page | LLM switch off by default, rate limit per client, spending limit at the provider |
| The rewriter changes the meaning of a follow-up, or adds a constraint the user never stated | The rewritten question is shown in the UI ("Understood as: …"); conversation set with expected rewrites; standalone questions must pass unchanged |
| Crafted history sent from the browser (it is client input) | History reaches only the rewriter, is capped in turns and length, and is never evidence; citations come only from the current retrieval |
| Text-to-SQL misused through a crafted question | Executed as `rag_reader`: `SELECT` on views only, statement timeout, no service key in the API |
| A gate that blocks good changes because of noise | Tolerances from repeated champion runs; evaluation only on relevant pull requests; frozen snapshot |
| Filtered vector search returns fewer than k rows (HNSW filters after searching) | `hnsw.iterative_scan` or exact search; a test requires k results under the version filter |
| The free 500 MB fills up (several embedding sets, raw and normalised text, `eval_snapshot`) | Storage measured before the snapshot is built; the snapshot copies only what evaluation reads; `halfvec` if needed; fallback: restore the dump in a CI service container |
| Exact article references missed by full-text search | Exact match on normalised `(code, ref)` in the full-text retriever, checked with `ts_debug` |
| Supabase free projects may pause after a period without activity (to verify in the current plan terms) | Nothing keeps it awake on purpose; before a demo the project is restored from the dashboard and the switch is turned on (demo checklist in the README) |
| An answer reports a penalty that was later rescinded | `outcome_status` contract; the late-documents step regenerates the chunk; a test set of decisions with known reviews (Monaco 2026) |
| Agent loops that do not converge, or spend many steps on simple questions | `max_steps` and token budget per question; steps per question reported per type; a question type where the agent costs more without gaining quality is flagged in the comparison table |
| Agent reaching a wrong conclusion across hops (an early wrong precedent carried to the end) | The evidence check runs on the final claims, not on the path; hop coverage is measured against the expected sources of the multi-hop set |

## Open items to verify

Step 1 is done: see [`e1_findings.md`](e1_findings.md).

- Supabase free plan: pausing policy.
- Free-tier host for the API (memory, sleep on idle, cold start).

## Change rule

Any change to a frozen contract, the scope or a tool is first recorded as one line in `DECISIONS.md` (date, what changed and why), then made in the code and in this document.
