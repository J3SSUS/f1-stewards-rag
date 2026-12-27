"""The evaluation sets read from `db-test`, through the views of `rag_reader`."""

from datetime import date

import psycopg

from src.eval.golden import Version, read_golden
from src.eval.precedents import read_precedents


def test_read_the_sets(schema, insert, article, decision, document, role_urls):
    schema.execute("update events set event_date = '2025-05-25'")
    schema.execute("update regulation_issues set effective_from = '2025-04-30'")
    article_id = insert("articles", **{**article, "ref": "34.14a"})
    good = insert("decisions", **decision, fact="A breach of Article 34.14 a).")
    doubtful = insert(
        "decisions",
        **{**decision, "doc_id": document(81), "doc_number": 81, "fact": "Unsafe release."},
    )
    code = "F1_SPORTING_REGULATIONS"
    rows = [
        (good, "34.14a", article_id, "exact"),
        (doubtful, "34.14a", article_id, "exact"),
        (doubtful, "99.9", None, "unresolved"),
    ]
    for decision_id, ref, linked, resolution in rows:
        insert(
            "decision_citations",
            decision_id=decision_id,
            code=code,
            ref=ref,
            article_id=linked,
            resolution=resolution,
        )
    with psycopg.connect(role_urls["rag_reader"]) as reader:
        [question] = read_golden(reader)
        first, second = read_precedents(reader)
    assert question.decision_id == good
    assert question.text == "A breach of the regulations."
    assert question.expected == (Version(code, "34.14a", date(2025, 4, 30)),)
    # a doubtful citation leaves a decision out of the golden set, but not of this one
    assert (first.decision_id, first.relevant) == (good, (doubtful,))
    assert (second.decision_id, second.relevant) == (doubtful, (good,))
    assert second.articles == ((code, "34.14a"), (code, "99.9"))
