"""Backfill and reparse on `db-test` with a fake fetcher: invented pages and texts, no network.
The fake PDF is the text itself, so `extract` is `bytes.decode`."""

import time
from datetime import date
from pathlib import Path

import pytest

from src.ingestion import fia_site, store
from src.ingestion.events import Event
from src.ingestion.fetch import Pdf
from src.ingestion.run import Pipeline

SEASON_PATH = "/documents/season/season-2026-2072"
EVENT_PATH = "/documents/season/2026/event/Monaco Grand Prix"
CALENDAR = [Event(2026, "Monaco Grand Prix", 6, date(2026, 6, 7))]

SUMMONS = """2026 MONACO GRAND PRIX
From The Stewards      Document 79
The driver and team representative are required to report to the Stewards at 16:00 in relation
to the incident below:
No / Driver 12 - Ada Example
Reason Alleged unsafe release.
"""
DECISION = """2026 MONACO GRAND PRIX
From The Stewards      Document 80
The Stewards, having received a report from the Race Director, summoned (document 79), heard
from the driver and team representatives, have considered the following matter and determine
the following:
No / Driver 12 - Ada Example
Competitor Example Racing
Time 15:36
Session Race
Fact Car 12 was released into the path of Car 43.
Infringement Breach of Article B1.6.2 a) of the FIA F1 Regulations.
Decision 5 second time penalty.
Reason The Stewards reviewed video evidence.
Competitors are reminded that they have the right to appeal certain decisions.
"""
BROKEN_DECISION = DECISION.replace("Decision 5 second", "Outcome 5 second").replace("80", "81")
REVIEW = """2026 MONACO GRAND PRIX
From The Stewards      Document 90
The Stewards have received a petition from Example Racing to review the Decision in Document
Number 80. Decision 3: the Stewards decide to rescind the Decision.
"""
TEXTS = {"79.pdf": SUMMONS, "80.pdf": DECISION, "81.pdf": BROKEN_DECISION, "90.pdf": REVIEW}


def row(title, href=None, recalled=False, when="07.06.26 16:00"):
    link = "" if recalled else f'<a href="/sites/default/files/{href}">'
    css = ' class="recalled-document"' if recalled else ""
    return (
        f'<li class="document-row"><div{css}>{link}<div class="title">{title}</div>'
        f'<span class="date-display-single">{when}</span></div></li>'
    )


class FakeFetcher:
    def __init__(self, rows):
        self.rows = rows
        self.downloads: list[str] = []

    def page(self, path):
        if path == fia_site.CHAMPIONSHIP_PATH:
            return f'<option value="{SEASON_PATH}">SEASON 2026</option>'
        if path == SEASON_PATH:
            return f'<option value="{EVENT_PATH}">Monaco Grand Prix</option>'
        assert path == EVENT_PATH
        return "<ul>" + "".join(self.rows) + "</ul>"

    def pdf(self, season, event, url):
        self.downloads.append(url)
        return Pdf(Path(url), TEXTS[url.rsplit("/", 1)[1]].encode(), downloaded=True)


ROWS = [
    row("Doc 79 - Summons - Car 12 - Unsafe release", "79.pdf"),
    row("Doc 80 - Infringement - Car 12 - Unsafe release", "80.pdf"),
    row("Doc 2 - Final Race Classification", "2.pdf"),
    row("Recalled - Doc 70 - Infringement - Car 12", recalled=True),
]


def run(conn, tmp_path, rows=ROWS, **kwargs):
    fetcher = FakeFetcher(rows)
    pipeline = Pipeline(
        conn, fetcher, schedule=lambda s: CALENDAR, extract=bytes.decode, report_dir=tmp_path
    )
    report = pipeline.backfill(date(2026, 1, 1), date(2026, 12, 31), **kwargs)
    return report, fetcher


TABLES = [
    "source_documents",
    "decisions",
    "decision_cars",
    "decision_citations",
    "document_links",
]


def snapshot(conn):
    return {t: conn.execute(f"select * from {t} order by 1").fetchall() for t in TABLES}


def test_a_run_loads_an_event(schema, tmp_path):
    report, fetcher = run(schema, tmp_path)
    assert len(fetcher.downloads) == 2 and report.new_docs == 2 and report.failed_docs == 0
    docs = schema.execute(
        "select doc_number, kind, status from source_documents order by doc_number"
    ).fetchall()
    assert docs == [(70, "decision", "recalled"), (79, "summons", "published")] + [
        (80, "decision", "published")
    ]
    assert schema.execute(
        "select penalty_type, penalty_value, session, incident_time from decisions"
    ).fetchone() == ("time_penalty", 5, "Race", "15:36")
    assert schema.execute("select car, driver, competitor from decision_cars").fetchall() == [
        (12, "Ada Example", "Example Racing")
    ]
    assert schema.execute("select code, ref from decision_citations").fetchall() == [
        ("F1_REGULATIONS", "B1.6.2a")
    ]
    link = schema.execute(
        """select l.relation, t.doc_number from document_links l
           join source_documents t on t.doc_id = l.to_doc_id"""
    ).fetchall()
    assert link == [("decides", 79)]  # to_doc_id filled at the end of the run
    assert [s["title"] for s in report.skipped_titles] == ["Doc 2 - Final Race Classification"]
    run_row = schema.execute(
        "select mode, new_docs, failed_docs, status from ingestion_runs"
    ).fetchone()
    assert run_row == ("backfill", 2, 0, "succeeded")
    assert (tmp_path / f"run-{report.run_id}.json").is_file()


def test_a_second_run_downloads_nothing_and_changes_no_row(schema, tmp_path):
    run(schema, tmp_path)
    before = snapshot(schema)
    report, fetcher = run(schema, tmp_path)
    assert fetcher.downloads == [] and report.new_docs == 0
    assert snapshot(schema) == before


def test_a_failing_document_leaves_no_rows_and_the_next_one_loads(schema, tmp_path, monkeypatch):
    original = store._children

    def failing(conn, doc_id, event_id, parsed):
        if parsed.doc_number == 79:
            original(conn, doc_id, event_id, parsed)
            raise RuntimeError("disk full")
        original(conn, doc_id, event_id, parsed)

    monkeypatch.setattr(store, "_children", failing)
    report, _ = run(schema, tmp_path)
    numbers = schema.execute(
        "select doc_number from source_documents where status = 'published'"
    ).fetchall()
    assert numbers == [(80,)]
    assert report.failed_docs == 1 and "disk full" in report.failed[0]["error"]
    # the next run retries it: its URL was never stored
    monkeypatch.setattr(store, "_children", original)
    report, fetcher = run(schema, tmp_path)
    assert fetcher.downloads == ["https://www.fia.com/sites/default/files/79.pdf"]


def test_a_parse_failure_keeps_the_document_with_its_error(schema, tmp_path):
    report, _ = run(schema, tmp_path, rows=[row("Doc 81 - Infringement - Car 12", "81.pdf")])
    assert schema.execute("select kind, parse_error from source_documents").fetchone() == (
        "decision",
        "decision without a Decision field",
    )
    assert schema.execute("select count(*) from decisions").fetchone() == (0,)
    assert report.failed_docs == 1


def test_a_recalled_entry_is_not_duplicated(schema, tmp_path):
    run(schema, tmp_path)
    run(schema, tmp_path)
    assert schema.execute(
        "select count(*) from source_documents where status = 'recalled'"
    ).fetchone() == (1,)


def test_a_recalled_entry_of_a_stored_document_recalls_it_and_keeps_its_file(schema, tmp_path):
    run(schema, tmp_path)
    rows = [*ROWS, row("Recalled - Doc 80 - Infringement - Car 12", recalled=True)]
    run(schema, tmp_path, rows=rows)
    assert schema.execute(
        "select status, url is not null from source_documents where doc_number = 80"
    ).fetchall() == [("recalled", True)]


def test_a_review_sets_the_outcome_of_its_decision(schema, tmp_path):
    run(schema, tmp_path, rows=[*ROWS, row("Doc 90 - Decision - Right of Review", "90.pdf")])
    assert schema.execute(
        """select d.outcome_status, r.doc_number from decisions d
           join source_documents r on r.doc_id = d.outcome_doc_id"""
    ).fetchone() == ("rescinded", 90)


def test_dry_run_downloads_and_writes_nothing(schema, tmp_path):
    report, fetcher = run(schema, tmp_path, dry_run=True)
    assert fetcher.downloads == [] and len(report.to_download) == 2
    assert schema.execute("select count(*) from source_documents").fetchone() == (0,)
    assert schema.execute("select count(*) from ingestion_runs").fetchone() == (0,)


def test_reparse_keeps_decision_id(schema, tmp_path):
    run(schema, tmp_path)
    (decision_id,) = schema.execute("select decision_id from decisions").fetchone()
    schema.execute("update decisions set penalty_type = 'other', penalty_value = null")
    pipeline = Pipeline(schema, report_dir=tmp_path)
    report = pipeline.reparse()
    assert schema.execute(
        "select decision_id, penalty_type, penalty_value from decisions"
    ).fetchone() == (decision_id, "time_penalty", 5)
    assert schema.execute(
        "select mode, status from ingestion_runs where run_id = %s", (report.run_id,)
    ).fetchone() == ("reparse", "succeeded")


def test_reparse_of_one_event_leaves_the_others_alone(schema, tmp_path):
    run(schema, tmp_path)
    schema.execute("insert into events (season, name) values (2026, 'Austrian Grand Prix')")
    schema.execute("update decisions set penalty_type = 'other'")
    query = "select penalty_type from decisions"
    with pytest.raises(SystemExit, match="Austrian"):  # an event without documents
        Pipeline(schema, report_dir=tmp_path).reparse(event_filter="Austrian Grand Prix")
    assert schema.execute(query).fetchone() == ("other",)
    assert schema.execute("select count(*) from ingestion_runs").fetchone() == (1,)
    Pipeline(schema, report_dir=tmp_path).reparse(season=2026, event_filter="MONACO GRAND PRIX")
    assert schema.execute(query).fetchone() == ("time_penalty",)


@pytest.mark.parametrize("failed_only", [True])
def test_reparse_failed_only_fixes_a_parse_error(schema, tmp_path, failed_only):
    run(schema, tmp_path, rows=[row("Doc 81 - Infringement - Car 12", "81.pdf")])
    schema.execute("update source_documents set raw_text = %s", (DECISION.replace("80", "81"),))
    Pipeline(schema, report_dir=tmp_path).reparse(failed_only=failed_only)
    assert schema.execute("select parse_error from source_documents").fetchone() == (None,)
    assert schema.execute("select doc_number from decisions").fetchone() == (81,)


def test_a_dropped_connection_is_opened_again_and_nothing_is_lost(
    schema, empty_db_url, tmp_path, monkeypatch
):
    import psycopg

    original = store.store_document
    dropped = []

    def drop_once(conn, downloaded, parsed):
        if parsed.doc_number == 80 and not dropped:
            dropped.append(True)
            conn.close()  # what Supabase did after an hour: the next statement fails
        return original(conn, downloaded, parsed)

    monkeypatch.setattr(store, "store_document", drop_once)
    fetcher = FakeFetcher(ROWS)
    pipeline = Pipeline(
        psycopg.connect(empty_db_url, autocommit=True),
        fetcher,
        schedule=lambda s: CALENDAR,
        extract=bytes.decode,
        report_dir=tmp_path,
        reconnect=lambda: psycopg.connect(empty_db_url, autocommit=True),
    )
    report = pipeline.backfill(date(2026, 1, 1), date(2026, 12, 31))
    assert dropped and report.new_docs == 2 and report.failed_docs == 0
    assert schema.execute(
        "select count(*) from source_documents where status = 'published'"
    ).fetchone() == (2,)
    assert schema.execute("select status from ingestion_runs").fetchone() == ("succeeded",)


def test_without_a_connection_the_run_stops_instead_of_failing_every_document(
    schema, empty_db_url, tmp_path, monkeypatch
):
    import psycopg

    original = store.store_document

    def drop(conn, downloaded, parsed):
        conn.close()
        return original(conn, downloaded, parsed)

    monkeypatch.setattr(store, "store_document", drop)
    pipeline = Pipeline(
        psycopg.connect(empty_db_url, autocommit=True),
        FakeFetcher(ROWS),
        schedule=lambda s: CALENDAR,
        extract=bytes.decode,
        report_dir=tmp_path,
        reconnect=lambda: psycopg.connect(empty_db_url, autocommit=True),
    )
    with pytest.raises(psycopg.OperationalError):
        pipeline.backfill(date(2026, 1, 1), date(2026, 12, 31))
    assert schema.execute("select status from ingestion_runs").fetchone() == ("failed",)


def test_a_transaction_left_open_by_a_sleeping_machine_frees_its_lock_and_is_retried(
    schema, empty_db_url, tmp_path, monkeypatch
):
    from src.ingestion import run

    original = store.store_document
    slept = []

    def sleep_once(conn, downloaded, parsed):
        if slept:
            return original(conn, downloaded, parsed)
        slept.append(True)
        conn.execute("set idle_in_transaction_session_timeout = '50ms'")
        with conn.transaction():
            original(conn, downloaded, parsed)  # holds the lock on the url
            conn.execute("select 1")
            time.sleep(0.5)  # the server ends the session, as it would after 60 s
            conn.execute("select 1")

    monkeypatch.setattr(store, "store_document", sleep_once)
    pipeline = Pipeline(
        run.connect(empty_db_url),
        FakeFetcher(ROWS),
        schedule=lambda s: CALENDAR,
        extract=bytes.decode,
        report_dir=tmp_path,
        reconnect=lambda: run.connect(empty_db_url),
    )
    assert pipeline.conn.execute("show idle_in_transaction_session_timeout").fetchone() == ("1min",)
    report = pipeline.backfill(date(2026, 1, 1), date(2026, 12, 31))
    assert slept and report.new_docs == 2 and report.failed_docs == 0


def test_reparse_keeps_the_error_of_a_document_without_text(schema, tmp_path):
    def unreadable(content):
        raise ValueError("too many tokens")

    Pipeline(
        schema,
        FakeFetcher(ROWS),
        schedule=lambda s: CALENDAR,
        extract=unreadable,
        report_dir=tmp_path,
    ).backfill(date(2026, 1, 1), date(2026, 12, 31))
    query = "select distinct kind, parse_error from source_documents where raw_text = ''"
    assert schema.execute(query).fetchall() == [("unknown", "text: too many tokens")]
    report = Pipeline(schema, report_dir=tmp_path).reparse()
    assert schema.execute(query).fetchall() == [("unknown", "text: too many tokens")]
    assert report.failed_docs == 2
