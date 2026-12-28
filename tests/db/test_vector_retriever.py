"""The naive RAG retriever and its command on `db-test`, as `rag_reader`."""

from datetime import date
from itertools import product

import numpy as np
import pytest
from psycopg import errors

from src.eval import naive, run
from src.eval.config import load_eval_config
from src.eval.golden import GoldenQuestion, Version, read_versions
from src.eval.precedents import PrecedentQuestion
from src.eval.vectors import VectorFile
from src.index import search
from src.index.config import load_index_config
from src.ingestion.run import connect
from src.retrieval.vector import FixedChunkRetriever, fixed_query

INDEX = load_index_config()
CONFIG = INDEX.embedding
CHUNKS = 90  # of each source: more than the command asks for
RNG = np.random.default_rng(5)
VECTORS = RNG.normal(size=(2 * CHUNKS, CONFIG.dimensions))
QUESTIONS = {f"question {n}": RNG.normal(size=CONFIG.dimensions) for n in range(6)}


@pytest.fixture
def stored(schema, insert, article, decision, document):
    """Fixed chunks of an issue and of 90 decisions, and one `structure` chunk equal to the first
    question."""
    article_id = insert("articles", **article)
    (issue_id,) = schema.execute("select issue_id from regulation_issues").fetchone()
    decisions = []

    def add(vector, **values):
        chunk_id = insert("chunks", **{"context_header": "", "chunking": "fixed"} | values)
        text = "[" + ",".join(map(str, vector)) + "]"
        insert("chunk_embeddings", chunk_id=chunk_id, model=CONFIG.model, embedding=text)
        return chunk_id

    for n in range(CHUNKS):
        chunk_id = add(VECTORS[n], issue_id=issue_id, chunk_index=n, text=f"Rule {n} " * 100)
        insert("chunk_articles", chunk_id=chunk_id, article_id=article_id)
        doc_id = document(1000 + n)
        decisions.append(insert("decisions", **{**decision, "doc_id": doc_id, "doc_number": n}))
        add(VECTORS[CHUNKS + n], decision_id=decisions[-1], chunk_index=0, text=f"Fact {n}")
    add(
        QUESTIONS["question 0"],
        article_id=article_id,
        chunk_index=0,
        text="Structure",
        chunking="structure",
    )
    return {"article": article_id, "decisions": decisions}


@pytest.fixture
def reader(stored, role_urls):
    with connect(role_urls["rag_reader"]) as conn:
        yield conn


def _retriever(conn, source, k=10, **options):
    return FixedChunkRetriever(
        conn=conn, embed_query=QUESTIONS.__getitem__, config=CONFIG, source=source, k=k, **options
    )


def _nearest(vectors, question, k):
    cosine = vectors @ question / np.linalg.norm(vectors, axis=1) / np.linalg.norm(question)
    order = np.argsort(-cosine)[:k]
    return list(order), cosine[order]


def test_always_k_fixed_chunks_of_the_source_in_order(reader, stored):
    """Both kinds of search take turns in one connection: neither may reuse the other's plan."""
    for (text, question), k, exact in product(QUESTIONS.items(), (1, 10, 80), (False, True)):
        rules = _retriever(reader, "regulations", k, exact=exact).invoke(text)
        order, cosine = _nearest(VECTORS[:CHUNKS], question, k)
        assert [d.page_content.split()[:2] for d in rules] == [["Rule", str(n)] for n in order]
        assert [d.metadata["score"] for d in rules] == pytest.approx(list(cosine), abs=1e-6)
        assert all(d.metadata["article_ids"] == [stored["article"]] for d in rules)

        decisions = _retriever(reader, "decisions", k, exact=exact).invoke(text)
        order, _ = _nearest(VECTORS[CHUNKS:], question, k)
        assert [d.metadata["decision_id"] for d in decisions] == [
            stored["decisions"][n] for n in order
        ]
        assert "article_ids" not in decisions[0].metadata


def test_the_settings_last_only_for_the_search(reader):
    settings = "select current_setting('hnsw.ef_search'), current_setting('enable_indexscan')"
    for exact in (True, False):
        _retriever(reader, "decisions", exact=exact).invoke("question 1")
    assert reader.execute(settings).fetchone() == ("40", "on")


def test_the_search_is_exact_unless_the_index_is_asked_for(reader, monkeypatch):
    seen = []
    execute = reader.execute
    monkeypatch.setattr(
        reader,
        "execute",
        lambda query, *args, **options: seen.append(query) or execute(query, *args, **options),
    )

    def written():
        return [q if isinstance(q, str) else q.as_string(reader) for q in seen]

    _retriever(reader, "decisions").invoke("question 1")
    assert "set local enable_indexscan = off" in written()
    seen.clear()
    _retriever(reader, "decisions", exact=False).invoke("question 1")
    assert "set local enable_indexscan = off" not in written()
    assert f"set local hnsw.ef_search = {search.EF_SEARCH}" in written()
    assert search.EF_SEARCH == 400


def test_the_search_uses_the_vector_index(reader):
    reader.execute("set enable_seqscan = off")
    reader.execute("set enable_sort = off")
    values = {"vector": str(QUESTIONS["question 0"].tolist()), "k": 5}
    for source in ("regulations", "decisions"):
        explain = b"explain (costs off) " + fixed_query(CONFIG, source).as_bytes(reader)
        plan = "\n".join(row[0] for row in reader.execute(explain, values))
        assert "Index Scan using chunk_embeddings_text_embedding_3_small_idx" in plan


def test_the_connection_cannot_write(reader):
    _retriever(reader, "decisions").invoke("question 1")
    with pytest.raises((errors.InsufficientPrivilege, errors.ReadOnlySqlTransaction)):
        reader.execute("delete from chunks")


@pytest.fixture
def questions(schema, stored):
    day = date(2026, 7, 5)
    version = read_versions(schema)[stored["article"]]
    assert isinstance(version, Version)
    rule = GoldenQuestion(stored["decisions"][0], day, "question 0", (version,))
    others = [
        PrecedentQuestion(
            source, day, text, (("ISC", "Article 1"),), tuple(stored["decisions"][9:])
        )
        for source, text in zip(stored["decisions"], QUESTIONS, strict=False)
    ]
    return {run.GOLDEN: [rule], run.PRECEDENTS: others}


@pytest.fixture
def run_naive(schema, reader, role_urls, questions, tmp_path):
    def _run(log=lambda records: None, client=None, yes=False):
        return run.run_naive(
            questions,
            read_versions(schema),
            load_eval_config(),
            INDEX,
            lambda: connect(role_urls["rag_reader"]),
            client,
            yes,
            tmp_path,
            log,
        )

    file = VectorFile(tmp_path / "queries", CONFIG)
    file.add(list(QUESTIONS), list(QUESTIONS.values()))
    return _run


@pytest.mark.parametrize("timed", [100, 2])  # with 2, the others go in parallel
def test_the_command_measures_both_sets(run_naive, monkeypatch, capsys, timed, stored):
    monkeypatch.setattr(naive, "TIMED", timed)
    logged = []
    assert run_naive(logged.extend) == 0
    golden, precedents = logged
    assert golden.setup.system == "naive_rag"
    assert (golden.setup.chunking, golden.setup.chunk_overlap) == ("fixed", 0)
    assert golden.rows[0].values["strict_recall_at_10"] == 1  # every chunk covers the article
    assert golden.extra == {"index_agreement_with_exact_search": 1}
    assert len(precedents.latencies_ms) == min(timed, 6)
    for row, question in zip(precedents.rows, QUESTIONS.values(), strict=True):
        order, _ = _nearest(VECTORS[CHUNKS:], question, 30)
        ranked = [stored["decisions"][n] for n in order]
        assert [i for (i,) in row.results] == [i for i in ranked if i != row.decision_id][:20]
    assert "the index finds 100.0% of the 10 nearest" in capsys.readouterr().out


def test_too_few_results_stop_the_run(run_naive, monkeypatch):
    monkeypatch.setitem(run.DEPTH, run.PRECEDENTS, CHUNKS + 1)
    with pytest.raises(naive.TooFewResults, match="90 results from decisions, not 91"):
        run_naive()


def test_a_missing_vector_is_not_paid_without_yes(run_naive, questions, capsys):
    questions[run.GOLDEN][0] = GoldenQuestion(1, date(2026, 7, 5), "new question", ())
    assert run_naive() == 0
    assert "Use --yes" in capsys.readouterr().out
