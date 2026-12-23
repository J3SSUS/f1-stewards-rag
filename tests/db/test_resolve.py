"""Citations to the version in force on the event date, on `db-test`."""

from datetime import date

import psycopg
import pytest

from src.common import refs
from src.ingestion.parsers.issue import IssueText
from src.ingestion.parsers.regulation import Article
from src.ingestion.regulation_sources import Issue
from src.ingestion.resolve import resolve_citations
from src.ingestion.run import Pipeline
from src.ingestion.store import store_issue
from tests.db.test_ingestion_run import run

F1, ISC = refs.F1_REGULATIONS, refs.ISC
ART = "Appendix L, Chapter IV, Article 2"
NOW = date(2026, 12, 1)


def text(articles):
    found = [Article(ref, refs.parent(ISC, ref), None, body, 1) for ref, body in articles.items()]
    return IssueText("raw", "clean", found, 0, [])


@pytest.fixture
def stored(schema):
    """Store an issue written as `ref: text`."""

    def _store(code, section, start, end, articles):
        url = f"https://example.com/{section}-{start}.pdf"
        number = start.isoformat()
        issue = Issue(code, section, start.year, "t", url, number, None, None, start, end)
        store_issue(schema, issue, number, NOW, text(articles))

    return _store


@pytest.fixture
def cite(schema, insert):
    """Store a decision that cites one article, and return what its citation resolves to."""
    numbers = iter(range(1, 100))

    def _cite(code, ref, day, earlier=lambda section, season: None):
        n = next(numbers)
        event = insert("events", season=day.year if day else 2026, name=f"GP {n}", event_date=day)
        doc = insert(
            "source_documents",
            event_id=event,
            kind="decision",
            title=f"Doc {n}",
            url=f"u{n}",
            sha256="s",
        )
        decision = insert(
            "decisions",
            doc_id=doc,
            event_id=event,
            doc_number=n,
            decision="x",
            penalty_type="other",
        )
        insert("decision_citations", decision_id=decision, code=code, ref=ref)
        resolved = resolve_citations(schema, earlier)
        article_ref, body, resolution = schema.execute(
            """select a.ref, a.text, c.resolution from decision_citations c
               left join articles a using (article_id) where c.decision_id = %s""",
            (decision,),
        ).fetchone()
        reasons = {row["doc_number"]: row["reason"] for row in resolved.unresolved}
        return resolution, article_ref, body, reasons.get(n)

    return _cite


@pytest.fixture
def section_b(stored):
    stored(F1, "B", date(2026, 1, 1), date(2026, 5, 31), {"B1": "t", "B1.6": "p", "B1.6a": "old"})
    stored(F1, "B", date(2026, 6, 1), date(2026, 8, 31), {"B1": "t", "B1.6": "p", "B1.6a": "new"})


@pytest.mark.parametrize(
    ("day", "body"),
    [
        (date(2026, 1, 1), "old"),
        (date(2026, 5, 31), "old"),
        (date(2026, 6, 1), "new"),
        (date(2026, 8, 31), "new"),
    ],
)
def test_exact_on_the_first_and_last_day_of_an_issue(section_b, cite, day, body):
    assert cite(F1, "B1.6a", day) == ("exact", "B1.6a", body, None)


def test_a_missing_level_goes_to_the_nearest_one_above(section_b, cite):
    day = date(2026, 6, 7)
    assert cite(F1, "B1.6a.iii", day) == ("parent", "B1.6a", "new", None)
    assert cite(F1, "B1.7.2c", day) == ("parent", "B1", "t", None)


@pytest.mark.parametrize(
    ("code", "ref", "day", "reason"),
    [
        (F1, "B9.1", date(2026, 6, 7), "does not exist"),
        (F1, "B1.6a", date(2026, 9, 1), "no issue covers"),
        (F1, "B1.6a", date(2025, 12, 31), "no issue covers"),
        (F1, "B1.6a", None, "no date"),
        (F1, "C1.1", date(2026, 6, 7), "no issue of this document"),
        (ISC, "Appendix B, Article 2", date(2026, 6, 7), "no issue of this document"),
    ],
)
def test_unresolved_with_its_reason(section_b, cite, code, ref, day, reason):
    resolution, article_ref, _, why = cite(code, ref, day)
    assert (resolution, article_ref) == ("unresolved", None) and reason in why


def test_an_appendix_article_is_uncertain_the_year_it_changes(stored, cite):
    editions = {
        2023: {ART: "t", f"{ART} c)": "old", f"{ART} d)": "same", f"{ART} e)": "leaves"},
        2024: {ART: "t", f"{ART} c)": "new", f"{ART} d)": "same", f"{ART} f)": "arrives"},
        2025: {ART: "t", f"{ART} c)": "new", f"{ART} d)": "same", f"{ART} f)": "arrives"},
    }
    for year, articles in editions.items():
        stored(ISC, "Appendix L", date(year, 1, 1), date(year, 12, 31), articles)
    assert cite(ISC, f"{ART} c)", date(2024, 5, 1))[:3] == ("uncertain", f"{ART} c)", "new")
    assert cite(ISC, f"{ART} c)", date(2025, 5, 1))[:3] == ("exact", f"{ART} c)", "new")
    assert cite(ISC, f"{ART} d)", date(2024, 5, 1))[:3] == ("exact", f"{ART} d)", "same")
    assert cite(ISC, f"{ART} f)", date(2024, 5, 1))[0] == "uncertain"  # new that year
    assert cite(ISC, f"{ART} e)", date(2024, 5, 1))[:2] == ("uncertain", ART)  # gone that year
    assert cite(ISC, f"{ART} z)", date(2024, 5, 1))[:2] == ("parent", ART)  # in neither
    assert cite(ISC, f"{ART} d)", date(2023, 5, 1))[0] == "uncertain"  # nothing to compare


def test_the_first_edition_is_compared_with_one_that_is_not_stored(schema, stored, cite):
    stored(ISC, "Appendix L", date(2022, 1, 1), date(2022, 12, 31), {ART: "same", "x": "y"})
    asked = []

    def earlier(section, season):
        asked.append((section, season))
        return [Article(ART, None, None, "same\n", 1)]

    assert cite(ISC, ART, date(2022, 5, 1), earlier)[0] == "exact"
    assert asked == [("Appendix L", 2021)]
    resolved = resolve_citations(schema)  # without the edition of 2021 in the cache
    assert resolved.counts["uncertain"] == 1 and resolved.not_compared == ["Appendix L 2022"]


def test_the_code_changes_during_the_year_and_is_exact(stored, cite):
    stored(ISC, None, date(2026, 1, 1), date(2026, 6, 25), {"Article 12": "old"})
    stored(ISC, None, date(2026, 6, 26), None, {"Article 12": "new"})
    assert cite(ISC, "Article 12", date(2026, 7, 1))[:3] == ("exact", "Article 12", "new")
    assert cite(ISC, "Article 12.2 a)", date(2026, 1, 9))[:3] == ("parent", "Article 12", "old")


def test_resolving_twice_changes_nothing(schema, section_b, cite):
    cite(F1, "B1.6a", date(2026, 6, 7))
    cite(F1, "B9.1", date(2026, 6, 7))
    query = "select xmin, * from decision_citations order by decision_id"
    before = schema.execute(query).fetchall()
    assert resolve_citations(schema).changed == 0
    assert schema.execute(query).fetchall() == before


LINKS = "select decision_id, code, ref, article_id, resolution from decision_citations"


def test_backfill_and_reparse_end_with_the_same_links(schema, stored, tmp_path):
    stored(F1, "B", date(2026, 1, 1), None, {"B1.6.2": "p", "B1.6.2a": "x"})
    report, _ = run(schema, tmp_path)
    links = schema.execute(LINKS).fetchall()
    assert [(ref, resolution) for _, _, ref, _, resolution in links] == [("B1.6.2a", "exact")]
    assert report.citations == {"exact": 1, "parent": 0, "uncertain": 0, "unresolved": 0}
    report = Pipeline(schema, report_dir=tmp_path).reparse()
    assert schema.execute(LINKS).fetchall() == links and report.unresolved_citations == []


def test_a_connection_dropped_while_resolving_is_opened_again(
    schema, empty_db_url, stored, tmp_path, monkeypatch
):
    stored(F1, "B", date(2026, 1, 1), None, {"B1.6.2": "p", "B1.6.2a": "x"})
    run(schema, tmp_path)
    schema.execute("update decision_citations set article_id = null, resolution = 'unresolved'")
    dropped = []

    def drop_once(conn, earlier):
        if not dropped:
            dropped.append(True)
            conn.close()
        return resolve_citations(conn, earlier)

    monkeypatch.setattr("src.ingestion.run.resolve_citations", drop_once)

    def connect():
        return psycopg.connect(empty_db_url, autocommit=True)

    pipeline = Pipeline(connect(), report_dir=tmp_path, reconnect=connect)
    report = pipeline.reparse()
    pipeline.conn.close()
    assert dropped and report.citations["exact"] == 1
    query = "select status from ingestion_runs where run_id = %s"
    assert schema.execute(query, (report.run_id,)).fetchone() == ("succeeded",)
