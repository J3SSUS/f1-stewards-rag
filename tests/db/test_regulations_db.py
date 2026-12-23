"""The command `regulations` on `db-test`: a fake fetcher and issues written as `ref: text`."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest

from src.common import refs
from src.ingestion import run as run_module
from src.ingestion.fetch import Pdf
from src.ingestion.parsers.issue import IssueText
from src.ingestion.parsers.regulation import Article
from src.ingestion.regulation_sources import RegulationSources
from src.ingestion.run import Pipeline
from tests.ingestion.test_regulation_sources import item, page, section

SOURCES = RegulationSources(cache_dir="c", pages={"f1": "/f1", "isc": "/isc"}, guidelines=[])
B1, B2, B3 = (
    section("B", number, day)
    for number, day in [("01", "2025-12-30"), ("02", "2026-03-01"), ("03", "2026-06-01")]
)
TEXTS = {
    "01": {"B1": "GENERAL", "B1.1": "same", "B1.2": "old", "B1.3": "goes away"},
    "02": {"B1": "GENERAL", "B1.1": "same", "B1.2": "new"},
    "03": {"B1": "GENERAL", "B1.1": "same", "B1.2": "new", "B1.4": "arrives"},
}


class FakeFetcher:
    def __init__(self, items, texts):
        self.items, self.texts, self.downloads = items, texts, []

    def page(self, path):
        return page(*self.items) if path == "/f1" else page()

    def pdf_at(self, path, url):
        number = next(n for n in ("01", "02", "03") if f"iss_{n}" in url.lower())
        if number not in self.texts:
            raise OSError("404")
        downloaded = not path.is_file()
        if downloaded:
            self.downloads.append(number)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(number.encode())  # the bytes of the PDF never change
        return Pdf(path, number.encode(), downloaded)


def load(conn, tmp_path, items=(B1, B2, B3), texts=TEXTS, **kwargs):
    def read(content, code, section_):
        found = texts[content.decode()]
        if found is None:
            raise ValueError("No article heading found")
        articles = [
            Article(ref, "B1" if "." in ref else None, None, text, 1) for ref, text in found.items()
        ]
        return IssueText("raw", "clean", articles, 0, ["a warning"])

    fetcher = FakeFetcher(items, texts)
    pipeline = Pipeline(
        conn,
        fetcher,
        report_dir=tmp_path,
        read_issue=read,
        workers=lambda: ThreadPoolExecutor(1),
    )
    report = pipeline.regulations(SOURCES, [2025, 2026], root=tmp_path, **kwargs)
    return report, fetcher


def versions(conn):
    return conn.execute(
        """select a.ref, a.text, f.issue_no, t.issue_no from articles a
           join regulation_issues f on f.issue_id = a.valid_from_issue
           join regulation_issues t on t.issue_id = a.valid_to_issue
           order by a.ref, f.effective_from"""
    ).fetchall()


EXPECTED = [
    ("B1", "GENERAL", "01", "03"),
    ("B1.1", "same", "01", "03"),
    ("B1.2", "old", "01", "01"),
    ("B1.2", "new", "02", "03"),
    ("B1.3", "goes away", "01", "01"),
    ("B1.4", "arrives", "03", "03"),
]


def snapshot(conn):
    """`xmin` changes when a row is written, even with the same values."""
    tables = ("source_documents", "regulation_issues", "articles", "decision_citations")
    return {t: conn.execute(f"select xmin, * from {t} order by 2").fetchall() for t in tables}


def test_the_versions_of_three_issues(schema, tmp_path):
    report, fetcher = load(schema, tmp_path)
    assert versions(schema) == EXPECTED
    assert schema.execute(
        "select code, section, issue_no, effective_from, effective_to from regulation_issues"
        " order by effective_from"
    ).fetchall() == [
        ("F1_REGULATIONS", "B", "01", date(2026, 1, 1), date(2026, 2, 28)),
        ("F1_REGULATIONS", "B", "02", date(2026, 3, 1), date(2026, 5, 31)),
        ("F1_REGULATIONS", "B", "03", date(2026, 6, 1), None),
    ]
    assert schema.execute(
        "select distinct kind, event_id, raw_text, norm_text from source_documents"
    ).fetchall() == [("regulation", None, "raw", "clean")]
    assert (report.new_docs, report.failed_docs) == (3, 0) and len(fetcher.downloads) == 3
    second = report.issues[1]
    assert (second["new"], second["changed"], second["removed"]) == ([], ["B1.2"], ["B1.3"])
    assert second["warnings"] == ["a warning"]
    written = json.loads((tmp_path / f"run-{report.run_id}.json").read_text())
    assert len(written["issues"]) == 3
    assert schema.execute("select mode, status, new_docs from ingestion_runs").fetchall() == [
        ("backfill", "succeeded", 3)
    ]


def test_loading_twice_changes_nothing(schema, tmp_path):
    load(schema, tmp_path)
    before = snapshot(schema)
    report, fetcher = load(schema, tmp_path)
    assert snapshot(schema) == before
    assert fetcher.downloads == [] and report.new_docs == 0
    assert [issue["rows_written"] for issue in report.issues] == [0, 0, 0]


def test_an_issue_that_fails_is_reported_and_loaded_later(schema, tmp_path):
    missing = {n: t for n, t in TEXTS.items() if n != "02"}
    report, _ = load(schema, tmp_path, texts=missing)
    assert [f["error"] for f in report.failed] == ["download: 404"]
    report, _ = load(schema, tmp_path, texts=TEXTS | {"02": None})
    assert [f["error"] for f in report.failed] == ["parse: No article heading found"]
    assert schema.execute("select count(*) from regulation_issues").fetchone() == (2,)
    load(schema, tmp_path)
    assert versions(schema) == EXPECTED


def test_an_issue_is_stored_whole_or_not_at_all(schema, tmp_path):
    broken = TEXTS | {"02": {"B1": "GENERAL", "B1.1": None}}
    report, _ = load(schema, tmp_path, texts=broken)
    assert len(report.failed) == 1 and report.failed[0]["error"].startswith("store: ")
    assert schema.execute("select count(*) from source_documents").fetchone() == (2,)
    assert schema.execute("select count(*) from regulation_issues").fetchone() == (2,)


def test_a_new_issue_closes_the_previous_one(schema, tmp_path):
    load(schema, tmp_path, items=(B1, B2))
    assert versions(schema)[1] == ("B1.1", "same", "01", "02")
    load(schema, tmp_path)
    assert versions(schema) == EXPECTED
    ends = schema.execute("select effective_to from regulation_issues order by effective_from")
    assert [end for (end,) in ends] == [date(2026, 2, 28), date(2026, 5, 31), None]


def test_a_parser_fix_moves_the_versions_and_their_citations(schema, insert, tmp_path):
    event = insert("events", season=2026, name="Monaco Grand Prix", event_date="2026-03-15")
    doc = insert(
        "source_documents", event_id=event, kind="decision", title="Doc 1", url="u", sha256="s"
    )
    decision = insert(
        "decisions",
        doc_id=doc,
        event_id=event,
        doc_number=1,
        decision="x",
        penalty_type="other",
    )
    for ref in ("B1.1", "B1.2"):
        insert("decision_citations", decision_id=decision, code=refs.F1_REGULATIONS, ref=ref)
    links = """select c.ref, a.text, c.resolution from decision_citations c
               join articles a using (article_id) order by c.ref"""

    noise = TEXTS | {"02": TEXTS["02"] | {"B1.1": "same noise"}}
    report, _ = load(schema, tmp_path, texts=noise)
    assert report.changed_back == [
        {"code": "F1_REGULATIONS", "ref": "B1.1", "same_text_from": ["2026 01", "2026 03"]}
    ]
    assert schema.execute(links).fetchall() == [
        ("B1.1", "same noise", "exact"),
        ("B1.2", "new", "exact"),
    ]
    report, _ = load(schema, tmp_path)  # deletes the version that B1.1 was linked to
    assert versions(schema) == EXPECTED and report.changed_back == []
    assert schema.execute(links).fetchall() == [("B1.1", "same", "exact"), ("B1.2", "new", "exact")]


def test_the_filters_choose_the_issues_and_not_their_dates(schema, tmp_path):
    report, fetcher = load(schema, tmp_path, code="ISC")
    assert report.issues == [] and fetcher.downloads == []
    report, _ = load(schema, tmp_path, code="F1_REGULATIONS", season=2025)
    assert report.issues == []


def test_a_code_edition_without_a_date_is_reported(schema, tmp_path, monkeypatch):
    class OnlyTheCode(FakeFetcher):
        def page(self, path):
            title = "2026 International Sporting Code (FR-ENG)"
            return page(item(title, "09.07.26", "code_iss_01")) if path == "/isc" else page()

    first_pages = iter(["No date", "Application from 26th June 2026"])
    monkeypatch.setattr(run_module, "first_page_text", lambda content: next(first_pages))
    monkeypatch.setitem(globals(), "FakeFetcher", OnlyTheCode)
    report, _ = load(schema, tmp_path)
    assert report.failed[0]["error"].startswith("date: ")
    report, _ = load(schema, tmp_path, texts={"01": {"Article 1": "x"}})
    assert (report.issues[0]["issue_no"], report.failed) == ("2026-06-26", [])


def test_the_run_links_citations_with_the_edition_that_is_only_compared(schema, insert, tmp_path):
    """Appendix L 2021 is downloaded, compared with 2022 and not stored."""
    ref = "Appendix L, Chapter IV, Article 2"
    texts = {"01": {ref: "same"}, "02": {ref: "same"}}

    class OnlyTheAppendix(FakeFetcher):
        def page(self, path):
            editions = [
                item(
                    "Appendix L - Conduct – 2021", "15.12.21", "iss_01_publie_le_15_december_2021"
                ),
                item("Appendix L - Conduct – 2022", "07.12.22", "iss_02_publie_le_7_decembre_2022"),
            ]
            return page(*editions) if path == "/isc" else page()

    event = insert("events", season=2022, name="Monaco Grand Prix", event_date="2022-05-29")
    doc = insert(
        "source_documents", event_id=event, kind="decision", title="Doc 1", url="u", sha256="s"
    )
    decision = insert(
        "decisions",
        doc_id=doc,
        event_id=event,
        doc_number=1,
        decision="x",
        penalty_type="other",
    )
    insert("decision_citations", decision_id=decision, code=refs.ISC, ref=ref)
    fetcher = OnlyTheAppendix([], texts)
    pipeline = Pipeline(
        schema,
        fetcher,
        report_dir=tmp_path,
        read_issue=lambda content, code, section_: IssueText(
            "raw", "clean", [Article(ref, None, None, texts[content.decode()][ref], 1)], 0, []
        ),
        workers=lambda: ThreadPoolExecutor(1),
    )
    report = pipeline.regulations(SOURCES, [2022], root=tmp_path)
    assert sorted(fetcher.downloads) == ["01", "02"] and report.failed == []
    assert [issue["issue"] for issue in report.issues] == ["ISC Appendix L 2022"]
    assert schema.execute("select season from regulation_issues").fetchall() == [(2022,)]
    assert report.citations["exact"] == 1 and report.not_compared == []


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr("src.ingestion.run.Fetcher", None)
