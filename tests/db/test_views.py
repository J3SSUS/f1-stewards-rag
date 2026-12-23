import pytest
from psycopg.rows import dict_row


@pytest.fixture
def rows(schema):
    def _rows(query, *params):
        with schema.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(query, params).fetchall()

    return _rows


def test_rescinded_decision_shows_its_outcome_and_cars(rows, insert, document, decision):
    review = document(98, kind="right_of_review")
    decision_id = insert("decisions", **decision, outcome_status="rescinded", outcome_doc_id=review)
    for car, driver in ((43, "Driver B"), (12, "Driver A")):
        insert("decision_cars", decision_id=decision_id, car=car, driver=driver, competitor="Team")

    [row] = rows("select * from v_decisions")
    assert (row["season"], row["event"], row["doc_number"]) == (2026, "Monaco Grand Prix", 80)
    assert row["url"] == "https://example.com/80.pdf"
    assert (row["cars"], row["drivers"]) == ([12, 43], ["Driver A", "Driver B"])
    assert row["competitors"] == ["Team"]
    assert (row["penalty_type"], row["penalty_value"]) == ("time_penalty", 5)
    assert row["outcome_status"] == "rescinded"
    assert row["outcome_url"] == "https://example.com/98.pdf"


def test_decision_in_force_has_no_outcome_document(rows, insert, decision):
    insert("decisions", **decision)
    [row] = rows("select * from v_decisions")
    assert (row["outcome_status"], row["outcome_url"], row["cars"]) == ("in_force", None, [])


def test_superseded_and_recalled_documents_are_left_out(
    schema, rows, insert, document, decision, event_id
):
    def cite(decision_id):
        insert("decision_citations", decision_id=decision_id, code="ISC", ref="Article 2 d)")

    cite(insert("decisions", **decision))
    corrected_doc = document(80, sha256="corrected")
    corrected = insert("decisions", **{**decision, "doc_id": corrected_doc})
    cite(corrected)
    schema.execute(
        "update source_documents set superseded_by = %s where doc_id = %s",
        (corrected_doc, decision["doc_id"]),
    )
    recalled = document(81, status="recalled")
    cite(insert("decisions", **{**decision, "doc_id": recalled, "doc_number": 81}))

    assert rows("select decision_id from v_decisions") == [{"decision_id": corrected}]
    assert rows("select * from v_decision_citations") == [
        {
            "decision_id": corrected,
            "season": 2026,
            "event": "Monaco Grand Prix",
            "code": "ISC",
            "ref": "Article 2 d)",
            "article_id": None,
            "resolution": "unresolved",
        }
    ]


def test_one_article_version_per_date(schema, rows, insert, issue):
    """Issues 1 and 2 share a text, and issue 3 changes it."""
    dates = [("2025-01-01", "2025-03-31"), ("2025-04-01", "2025-06-30"), ("2025-07-01", None)]
    issues = []
    for number, (start, end) in enumerate(dates, start=1):
        doc_id = insert(
            "source_documents",
            kind="regulation",
            title=f"Issue {number}",
            url=f"https://example.com/issue-{number}.pdf",
            sha256=f"issue-{number}",
        )
        values = {"doc_id": doc_id, "issue_no": str(number)}
        values |= {"effective_from": start, "effective_to": end}
        issues.append(insert("regulation_issues", **{**issue, **values}))
    for text, first, last in (("old", 0, 1), ("new", 2, 2)):
        insert(
            "articles",
            code=issue["code"],
            ref="33.3",
            text=text,
            text_sha256=text,
            valid_from_issue=issues[first],
            valid_to_issue=issues[last],
        )

    def in_force(day):
        return [
            (row["text"], row["url"])
            for row in rows(
                "select * from v_articles where ref = '33.3' and in_force_from <= %s"
                " and (in_force_to is null or in_force_to >= %s)",
                day,
                day,
            )
        ]

    old = [("old", "https://example.com/issue-2.pdf")]
    new = [("new", "https://example.com/issue-3.pdf")]
    assert in_force("2024-12-31") == []
    for day in ("2025-01-01", "2025-03-31", "2025-04-01", "2025-06-30"):
        assert in_force(day) == old, day
    for day in ("2025-07-01", "2026-12-13"):
        assert in_force(day) == new, day


def test_freshness_has_one_row_even_without_data(rows):
    [row] = rows("select * from v_freshness")
    assert set(row.values()) == {None}


def test_freshness_shows_the_newest_event_document_and_the_last_good_run(rows, insert, document):
    document(84, published_at="2026-06-07T18:00Z")
    document(85, published_at="2026-06-07T20:00Z")
    document(86, published_at="2026-06-07T21:00Z", status="recalled")
    run = {"mode": "backfill", "window_from": "2026-06-01", "window_to": "2026-06-30"}
    insert("ingestion_runs", **run, status="succeeded", finished_at="2026-06-08T10:00Z")
    insert("ingestion_runs", **run, status="failed", finished_at="2026-06-09T10:00Z")

    [row] = rows("select * from v_freshness")
    assert (row["season"], row["event"], row["doc_number"]) == (2026, "Monaco Grand Prix", 85)
    assert row["last_successful_run"].isoformat().startswith("2026-06-08")
