"""Ingestion commands (specs 02 and 03).

    uv run python -m src.ingestion.run backfill --from 2022-01-01 --to 2026-12-31 \\
        [--event "Monaco Grand Prix"] [--dry-run]
    uv run python -m src.ingestion.run reparse [--failed-only] [--season 2023] \\
        [--event "Monaco Grand Prix"]
    uv run python -m src.ingestion.run regulations [--code ISC] [--season 2026] [--dry-run]

`backfill` loads the FastF1 calendar, reads the FIA season and event pages, downloads the
stewards' documents that are not stored yet and parses them, one transaction per document.
Running it again resumes it: stored URLs are not downloaded. `reparse` rebuilds every parse from
`raw_text` in the database, never from fia.com, and keeps `decision_id`.

`regulations` reads the two regulation pages of fia.com, downloads the issues that are not in the
cache and stores their article versions, one transaction per issue. Every issue is parsed on every
run, from the cache, so a parser fix only needs the same command again. With `--dry-run` it prints
the issues with their dates in force, downloads no PDF and needs no database.

Every other run ends by linking each citation to the article version in force on its event date
(`resolve.py`), and writes one `ingestion_runs` row and a report in
`data/reports/run-<run_id>.json`. They connect with `DATABASE_URL` and refuse the URLs of
`rag_reader` and `rag_writer`.
"""

import argparse
import contextlib
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Callable
from concurrent.futures import Executor, Future, ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

from src.common import refs
from src.common.config import ROOT, Settings
from src.ingestion import fia_site, regulation_sources, store
from src.ingestion.citations import parse_citations
from src.ingestion.decision_overrides import correct_fields, load_decision_overrides
from src.ingestion.events import (
    Event,
    EventMatcher,
    load_aliases,
    load_events,
    normalise_event_name,
    schedule_from_fastf1,
    store_events,
)
from src.ingestion.fetch import Fetcher, load_config
from src.ingestion.kinds import NOT_STEWARDS, classify, title_bucket
from src.ingestion.links import Review, links_of, load_overrides, outcomes, read_review, settle
from src.ingestion.parsers.decision import ParseError, doc_number, parse_decision
from src.ingestion.parsers.issue import IssueText, read_issue
from src.ingestion.penalties import parse_penalty
from src.ingestion.regulation_sources import (
    OUT_OF_SCOPE,
    Issue,
    RegulationSources,
    Selection,
    date_the_code,
    issue_path,
    load_sources,
    select,
)
from src.ingestion.resolve import resolve_citations
from src.ingestion.text import first_page_text, normalise, pdf_text

REPORT_DIR = ROOT / "data" / "reports"
API_ROLES = ("rag_reader", "rag_writer")


@dataclass
class Report:
    run_id: int | None = None
    mode: str = "backfill"
    window: tuple[str, str] | None = None
    new_docs: int = 0
    failed_docs: int = 0
    failed: list[dict] = field(default_factory=list)
    unmatched_events: list[dict] = field(default_factory=list)
    skipped_titles: list[dict] = field(default_factory=list)
    unknown_penalties: list[dict] = field(default_factory=list)
    unsupported_citations: list[dict] = field(default_factory=list)
    unread_reviews: list[dict] = field(default_factory=list)
    unresolved_links: list[dict] = field(default_factory=list)
    to_download: list[dict] = field(default_factory=list)  # --dry-run only
    citations: dict[str, int] = field(default_factory=dict)  # by resolution, the whole database
    unresolved_citations: list[dict] = field(default_factory=list)
    not_compared: list[str] = field(default_factory=list)  # appendices without a year before
    # regulations only
    issues: list[dict] = field(default_factory=list)
    left_out: list[dict] = field(default_factory=list)
    changed_back: list[dict] = field(default_factory=list)

    def write(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"run-{self.run_id if self.run_id is not None else 'dry'}.json"
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2, default=str))
        return path


def pdf_raw_text(content: bytes) -> str:
    return pdf_text(content).raw


@dataclass
class Pipeline:
    conn: object
    fetcher: object | None = None  # a Fetcher, or a fake in the tests; reparse needs none
    schedule: Callable[[int], list[Event]] = lambda season: schedule_from_fastf1(
        season, ROOT / "data" / "cache" / "fastf1"
    )
    extract: Callable[[bytes], str] = pdf_raw_text
    report_dir: Path = REPORT_DIR
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    reconnect: Callable[[], object] | None = None  # a new connection when the old one dropped
    read_issue: Callable[[bytes, str, str | None], IssueText] = read_issue
    regulations_dir: Path | None = None  # the cache of regulations; from the config if empty
    # a PDF takes seconds to parse, and each one is independent
    workers: Callable[[], Executor] = lambda: ProcessPoolExecutor(max_workers=4)

    def __post_init__(self):
        self.aliases = load_aliases()
        self.sponsors = self.aliases.sponsor_words
        self.overrides = load_overrides()
        self.decision_overrides = load_decision_overrides()
        self.event_ids: dict[tuple[int, str], int] = {}
        self.matcher: EventMatcher | None = None

    # --- parsing -----------------------------------------------------------------------------

    def _event_id(self, season: int, name: str | None, default: int, where: dict) -> int | None:
        if name is None:
            return default
        event = self.matcher.match(season, name) if self.matcher else None
        if event is None:
            self.report.unresolved_links.append({**where, "event": name})
            return None
        return self.event_ids.get((season, event.name))

    def parse(
        self, title: str, raw: str, number: int | None, season: int, event: str, event_id: int
    ) -> store.Parsed:
        norm = normalise(raw)
        kind = classify(title, norm)
        number = number or doc_number(norm)
        where = {"season": season, "event": event, "doc_number": number, "title": title}
        parsed = store.Parsed(kind, number, norm)
        if kind == "decision":
            try:
                if number is None:
                    raise ParseError("decision without a Document number")
                fields = parse_decision(norm)
            except ParseError as error:
                parsed.parse_error = str(error)
            else:
                fields.fields = correct_fields(
                    fields.fields, season, event, number, self.decision_overrides
                )
                penalty = parse_penalty(fields.get("decision"))
                cited = parse_citations(fields.get("infringement") or "")
                parsed.decision = store.DecisionRow(
                    number, fields.fields, penalty.type, penalty.value, penalty.points,
                    penalty.suspended, fields.cars, cited.citations,
                )  # fmt: skip
                if penalty.type == "other":
                    self.report.unknown_penalties.append(
                        {**where, "decision": fields.get("decision")}
                    )
                for text in cited.unsupported:
                    self.report.unsupported_citations.append({**where, "citation": text})
        if kind == "right_of_review":
            read = read_review(norm, number, event, self.sponsors)
            links = settle(read, season, event, number, self.overrides).links
        else:
            links = links_of(kind, norm, number, event, title, self.sponsors)
        for link in links:
            target = self._event_id(season, link.event, event_id, where)
            if target is not None:
                parsed.links.append(store.LinkRow(link.relation, target, link.doc_number))
        return parsed

    def _write(self, store_one: Callable[..., object], *args) -> None:
        """Run one document's transaction. A dropped connection (Supabase closes long-lived
        ones) is opened again and the document retried once; if that fails too the run stops,
        because every later document would fail the same way."""
        try:
            store_one(self.conn, *args)
        except psycopg.Error:  # ending an idle transaction is not an OperationalError
            if not self.conn.closed or self.reconnect is None:
                raise
            self.conn = self.reconnect()
            store_one(self.conn, *args)

    # --- runs ---------------------------------------------------------------------------------

    def _start(self, mode: str, start: date, end: date) -> None:
        self.report = Report(mode=mode, window=(start.isoformat(), end.isoformat()))
        (self.report.run_id,) = self.conn.execute(
            """insert into ingestion_runs (mode, window_from, window_to) values (%s, %s, %s)
               returning run_id""",
            (mode, start, end),
        ).fetchone()

    def _finish(self, status: str = "succeeded") -> Report:
        """End a run. Every step can be repeated, so a dropped connection is opened again once."""
        try:
            return self._end(status)
        except psycopg.Error:
            if not self.conn.closed or self.reconnect is None:
                raise
            return self._end(status)

    def _end(self, status: str) -> Report:
        if self.conn.closed and self.reconnect is not None:
            self.conn = self.reconnect()
        store.fill_link_targets(self.conn)
        self._outcomes()
        resolved = resolve_citations(self.conn, self._earlier_edition)
        self.report.citations = resolved.counts
        self.report.unresolved_citations = resolved.unresolved
        self.report.not_compared = resolved.not_compared
        if self.matcher:
            self.report.unmatched_events = [
                {"season": s, "event": n} for s, n in self.matcher.unmatched
            ]
        self.conn.execute(
            """update ingestion_runs set finished_at = now(), new_docs = %s, failed_docs = %s,
                   status = %s where run_id = %s""",
            (self.report.new_docs, self.report.failed_docs, status, self.report.run_id),
        )
        self.report.write(self.report_dir)
        return self.report

    def _earlier_edition(self, section: str, season: int) -> list | None:
        """The articles of an edition that is only compared, from the cache: Appendix L 2021."""
        directory = self.regulations_dir or ROOT / load_sources().cache_dir
        issue = Issue(refs.ISC, section, season, "", "https://www.fia.com/any.pdf")
        found = sorted(issue_path(directory, issue).parent.glob("*.pdf"))
        if not found:
            return None
        return self.read_issue(found[-1].read_bytes(), refs.ISC, section).articles

    def _close_failed(self) -> None:
        """Close an interrupted run: a dropped connection is opened again to record it."""
        if self.conn.closed and self.reconnect is not None:
            self.conn = self.reconnect()
        if not self.conn.closed:
            self._finish("failed")

    def _outcomes(self) -> None:
        found = []
        for doc_id, season, event, number, published, norm, targets in store.reviews(self.conn):
            read = read_review(norm or "", number, event, self.sponsors)
            settled = settle(read, season, event, number, self.overrides)
            if settled.via == "unread":
                self.report.unread_reviews.append(
                    {"season": season, "event": event, "doc_number": number}
                )
            when = (published or datetime(1970, 1, 1, tzinfo=UTC), doc_id)
            found.append(Review(doc_id, when, list(targets), settled.outcome))
        store.store_outcomes(self.conn, outcomes(found))

    def _fail(self, listed, season: int, event: str, error: str) -> None:
        self.report.failed_docs += 1
        self.report.failed.append(
            {"season": season, "event": event, "title": listed.title, "url": listed.url}
            | {"error": error}
        )

    def backfill(
        self, start: date, end: date, event_filter: str | None = None, dry_run: bool = False
    ) -> Report:
        seasons = range(start.year, end.year + 1)
        calendar = [e for season in seasons for e in self.schedule(season)]
        if dry_run:
            self.report = Report(mode="backfill", window=(start.isoformat(), end.isoformat()))
            events = calendar
        else:
            store_events(self.conn, calendar)
            events = load_events(self.conn)
            self._start("backfill", start, end)
        rows = self.conn.execute("select season, name, event_id from events").fetchall()
        self.event_ids = {(s, n): i for s, n, i in rows}
        self.matcher = EventMatcher(events, self.aliases)
        wanted = normalise_event_name(event_filter, self.sponsors) if event_filter else None
        urls = store.known_urls(self.conn)
        try:
            root = self.fetcher.page(fia_site.CHAMPIONSHIP_PATH)
            paths = fia_site.seasons(root)
            for season in seasons:
                if season not in paths:
                    self.report.unmatched_events.append({"season": season, "event": None})
                    continue
                page = (
                    root
                    if paths[season] == fia_site.CHAMPIONSHIP_PATH
                    else self.fetcher.page(paths[season])
                )
                for fia_name, path in fia_site.events(page):
                    self._event(season, fia_name, path, start, end, wanted, urls, dry_run)
        except BaseException:
            if not dry_run:
                self._close_failed()
            raise
        if dry_run:
            self.report.write(self.report_dir)
            return self.report
        return self._finish()

    def _event(self, season, fia_name, path, start, end, wanted, urls, dry_run) -> None:
        page = None
        if self.matcher.ambiguous(season, fia_name):  # repeated tests: the nearest date
            page = self.fetcher.page(path)
            dates = [d.published_at.date() for d in fia_site.documents(page) if d.published_at]
            event = self.matcher.match(season, fia_name, min(dates) if dates else None)
        else:
            event = self.matcher.match(season, fia_name)
        if event is None or not event.event_date or not start <= event.event_date <= end:
            return
        if wanted and wanted not in (
            normalise_event_name(event.base_name, self.sponsors),
            normalise_event_name(fia_name, self.sponsors),
        ):
            return
        event_id = self.event_ids.get((season, event.name))
        for listed in fia_site.documents(page or self.fetcher.page(path)):
            self._document(season, fia_name, event, event_id, listed, urls, dry_run)

    def _document(self, season, fia_name, event, event_id, listed, urls, dry_run) -> None:
        if title_bucket(listed.title) == NOT_STEWARDS:
            self.report.skipped_titles.append(
                {"season": season, "event": event.name, "title": listed.title, "url": listed.url}
            )
            return
        if listed.recalled:
            if not dry_run:
                store.store_recalled(self.conn, event_id, listed, classify(listed.title, None))
            return
        if not listed.url or listed.url in urls:
            return
        if dry_run:
            self.report.to_download.append(
                {"season": season, "event": event.name, "title": listed.title, "url": listed.url}
            )
            return
        try:
            pdf = self.fetcher.pdf(season, fia_name, listed.url)
        except Exception as error:  # noqa: BLE001 - reported, retried by the next run
            self._fail(listed, season, event.name, f"download: {error}")
            return
        try:
            raw, text_error = self.extract(pdf.content), None
        except Exception as error:  # noqa: BLE001 - stored without text, never dropped
            raw, text_error = "", f"text: {error}"
        downloaded = store.Downloaded(
            event_id, listed, hashlib.sha256(pdf.content).hexdigest(), self.now(), raw
        )
        try:
            parsed = self.parse(listed.title, raw, listed.doc_number, season, event.name, event_id)
            if text_error:
                parsed.kind, parsed.parse_error, parsed.decision = "unknown", text_error, None
            self._write(store.store_document, downloaded, parsed)
        except psycopg.OperationalError:
            raise  # the database is gone: stop, the next run resumes from the cache
        except Exception as error:  # noqa: BLE001 - the transaction left nothing behind
            self._fail(listed, season, event.name, f"store: {error}")
            return
        urls.add(listed.url)
        self.report.new_docs += 1
        if parsed.parse_error:
            self._fail(listed, season, event.name, f"parse: {parsed.parse_error}")

    def reparse(
        self, failed_only: bool = False, season: int | None = None, event_filter: str | None = None
    ) -> Report:
        query = """select d.doc_id, d.event_id, e.season, e.name, e.event_date, d.title,
                          d.raw_text, d.url, d.parse_error
                   from source_documents d join events e using (event_id)
                   where d.status = 'published' and d.raw_text is not null"""
        if failed_only:
            query += " and d.parse_error is not null"
        if season:
            query += " and e.season = %(season)s"
        rows = self.conn.execute(query + " order by d.doc_id", {"season": season}).fetchall()
        if event_filter:
            wanted = normalise_event_name(event_filter, self.sponsors)
            rows = [r for r in rows if normalise_event_name(r[3], self.sponsors) == wanted]
            if not rows:  # a misspelt name must not look like a run that had nothing to do
                raise SystemExit(f"No stored documents to reparse for the event {event_filter!r}.")
        dates = [row[4] for row in rows if row[4]] or [self.now().date()]
        self._start("reparse", min(dates), max(dates))
        self.matcher = EventMatcher(load_events(self.conn), self.aliases)
        found = self.conn.execute("select season, name, event_id from events").fetchall()
        self.event_ids = {(s, n): i for s, n, i in found}
        for doc_id, event_id, season_, event, _, title, raw, url, old_error in rows:
            listed = fia_site.ListedDocument(title, url, None, False, None)
            number = fia_site.doc_number_from_title(title)
            try:
                parsed = self.parse(title, raw, number, season_, event, event_id)
                if not raw.strip():  # nothing to parse: the document keeps its text error
                    error = old_error or "text: the stored document has no text"
                    parsed.kind, parsed.parse_error, parsed.decision = "unknown", error, None
                self._write(store.store_parse, doc_id, event_id, parsed)
            except psycopg.OperationalError:
                raise
            except Exception as error:  # noqa: BLE001
                self._fail(listed, season_, event, f"store: {error}")
                continue
            if parsed.parse_error:
                self._fail(listed, season_, event, f"parse: {parsed.parse_error}")
        return self._finish()

    def regulations(
        self,
        sources: RegulationSources,
        seasons: list[int],
        code: str | None = None,
        season: int | None = None,
        root: Path = ROOT,
    ) -> Report:
        self.regulations_dir = root / sources.cache_dir
        self._start("backfill", date(min(seasons), 1, 1), date(max(seasons), 12, 31))
        try:
            download = code in (None, refs.ISC)  # the Code has its dates only inside its PDFs
            selection, _ = find_issues(self.fetcher, sources, seasons, root, download)
            self.report.left_out = [asdict(left) for left in selection.left_out]
            chosen = [
                issue
                for issue in selection.issues
                if not issue.compare_only
                and code in (None, issue.code)
                and season in (None, issue.season)
            ]
            for issue in selection.issues:  # Appendix L 2021, for the end of the run
                if issue.compare_only and code in (None, issue.code):
                    self._issue_pdf(issue, issue_path(root / sources.cache_dir, issue))
            with self.workers() as workers:
                parsing: list[tuple[Issue, bytes, Future]] = []
                try:
                    for issue in chosen:
                        content = self._issue_pdf(
                            issue, issue_path(root / sources.cache_dir, issue)
                        )
                        if content is not None:
                            future = workers.submit(
                                self.read_issue, content, issue.code, issue.section
                            )
                            parsing.append((issue, content, future))
                    for issue, content, future in parsing:
                        self._issue(issue, content, future)
                except BaseException:
                    workers.shutdown(cancel_futures=True)
                    raise
            self.report.changed_back = store.changed_back(self.conn)
        except BaseException:
            self._close_failed()
            raise
        return self._finish()

    def _issue_pdf(self, issue: Issue, path: Path) -> bytes | None:
        """The PDF of an issue. One that cannot be loaded is reported and does not stop the run."""
        try:
            content = self.fetcher.pdf_at(path, issue.url).content
        except Exception as error:  # noqa: BLE001 - retried by the next run
            self._fail(issue, issue.season, None, f"download: {error}")
            return None
        if issue.effective_from is None and not issue.compare_only:
            self._fail(issue, issue.season, None, "date: no application date on the first page")
            return None
        return content

    def _issue(self, issue: Issue, content: bytes, parsed: Future) -> None:
        try:
            text = parsed.result()
        except Exception as error:  # noqa: BLE001
            self._fail(issue, issue.season, None, f"parse: {error}")
            return
        stored: list[store.StoredIssue] = []
        sha256 = hashlib.sha256(content).hexdigest()

        def store_one(conn, *args) -> None:
            stored.append(store.store_issue(conn, *args))

        try:
            self._write(store_one, issue, sha256, self.now(), text)
        except psycopg.OperationalError:
            raise
        except Exception as error:  # noqa: BLE001 - the transaction left nothing behind
            self._fail(issue, issue.season, None, f"store: {error}")
            return
        changes = stored[-1].changes
        self.report.new_docs += stored[-1].new_document
        total = len(text.articles)
        self.report.issues.append(
            {
                "issue": " ".join(filter(None, (issue.code, issue.section, str(issue.season)))),
                "issue_no": issue.issue_no,
                "effective_from": issue.effective_from,
                "effective_to": issue.effective_to,
                "days_apart": issue.days_apart if issue.days_apart > 7 else 0,
                "articles": total,
                "changed_share": round(len(changes.changed) / total, 3),
                "new": changes.new if len(changes.new) < total else "all",
                "changed": changes.changed,
                "removed": changes.removed,
                "rows_written": sum(map(len, (changes.delete, changes.update, changes.insert))),
                "struck_characters": text.struck,
                "warnings": text.warnings,
            }
        )


# --- regulations --------------------------------------------------------------------------------


def find_issues(
    fetcher,
    sources: RegulationSources,
    seasons: list[int],
    root: Path = ROOT,
    download: bool = False,
) -> tuple[Selection, bool]:
    """The issues to load, from the regulation pages, and whether every edition of the Code has
    its date: it is read from the cached PDF, and an edition not downloaded yet has none.
    `download` fetches those editions; one that fails stays without a date."""
    pages = [fetcher.page(path) for path in sources.pages.values()]
    items = [item for page in pages for item in regulation_sources.listed(page)]
    selection = select(items, sources.guidelines, seasons)

    def first_page(issue: Issue) -> str | None:
        path = issue_path(root / sources.cache_dir, issue)
        if download:
            with contextlib.suppress(Exception):  # the load asks for it again and reports it
                fetcher.pdf_at(path, issue.url)
        return first_page_text(path.read_bytes()) if path.is_file() else None

    issues, complete = date_the_code(selection.issues, first_page)
    return Selection(issues, selection.left_out), complete


def print_issues(
    selection: Selection, code_dated: bool, code: str | None = None, season: int | None = None
) -> None:
    """The issues with their dates in force, and what was left out. The filters only hide rows:
    the dates always come from the whole list."""
    shown = [i for i in selection.issues if code in (None, i.code) and season in (None, i.season)]
    print(f"{'issue':<37} {'no.':<12} {'from':<11} {'to':<11} notes")
    for i in shown:
        notes = [f"listed {i.days_apart} days apart"] if i.days_apart > 7 else []
        start, end = i.effective_from or "?", i.effective_to or "open"
        if i.compare_only:
            start = end = "-"
            notes.append("only compared, not stored")
        elif i.code == refs.ISC and i.section is None and not code_dated:
            end = "?"
            if i.effective_from is None:
                notes.append(f"date pending: PDF not read yet (published {i.published_on})")
        name = " ".join(filter(None, (i.code, i.section, str(i.season))))
        row = f"{name:<37} {i.issue_no or '?':<12} {start!s:<11} {end!s:<11} {'; '.join(notes)}"
        print(row.rstrip())
    stored = sum(not i.compare_only for i in shown)
    print(f"\n{stored} issues to load, {len(shown) - stored} only to compare")
    if code or season:
        return
    print("\nLeft out:")
    for reason, count in Counter(left.reason for left in selection.left_out).most_common():
        print(f"  {count:>4}  {reason}")
    for left in selection.left_out:
        if left.reason not in (OUT_OF_SCOPE, "season out of scope"):
            print(f"  - {left.title}: {left.reason}")


def print_citations(report: Report) -> None:
    print("citations: " + ", ".join(f"{n} {name}" for name, n in report.citations.items()))
    if report.not_compared:
        print(f"  no earlier edition to compare: {', '.join(report.not_compared)}")


def check_url(url: str, settings: Settings) -> None:
    """Refuse the connection strings of the API roles: ingestion writes with the admin role."""
    api_urls = {
        value.get_secret_value()
        for value in (settings.rag_reader_database_url, settings.rag_writer_database_url)
        if value
    }
    # The Supabase pooler expects the user as <role>.<project-ref>
    user = str(conninfo_to_dict(url).get("user", "")).split(".")[0]
    if url in api_urls or user in API_ROLES:
        raise SystemExit("DATABASE_URL is a rag_reader or rag_writer URL: use the admin URL.")


def connect(url: str) -> psycopg.Connection:
    """A connection for a long run. Keepalives: it is idle between two documents and the network
    must not drop it. The timeout: if this machine sleeps inside a transaction, the server ends
    it, so its locks are gone before the retry reaches the statement timeout (2 min)."""
    conn = psycopg.connect(
        url, autocommit=True, keepalives=1, keepalives_idle=30, keepalives_interval=10
    )
    conn.execute("set idle_in_transaction_session_timeout = '60s'")
    return conn


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.ingestion.run")
    commands = parser.add_subparsers(dest="command", required=True)
    backfill = commands.add_parser("backfill")
    backfill.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    backfill.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    backfill.add_argument("--event")
    backfill.add_argument("--dry-run", action="store_true")
    reparse = commands.add_parser("reparse")
    reparse.add_argument("--failed-only", action="store_true")
    reparse.add_argument("--season", type=int)
    reparse.add_argument("--event")
    regulations = commands.add_parser("regulations")
    regulations.add_argument("--code", choices=refs.CODES)
    regulations.add_argument("--season", type=int)
    regulations.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    config = load_config()
    if args.command == "regulations" and args.season and args.season not in config.seasons:
        parser.error(f"--season must be one of {config.seasons}")
    if args.command == "regulations" and args.dry_run:
        selection, code_dated = find_issues(Fetcher(config), load_sources(), config.seasons)
        print_issues(selection, code_dated, args.code, args.season)
        return 0

    settings = Settings()
    settings.require("database_url")
    url = settings.database_url.get_secret_value()
    check_url(url, settings)

    pipeline = Pipeline(connect(url), reconnect=lambda: connect(url))
    try:
        if args.command == "backfill":
            pipeline.fetcher = Fetcher(config)
            report = pipeline.backfill(args.start, args.end, args.event, args.dry_run)
        elif args.command == "regulations":
            pipeline.fetcher = Fetcher(config)
            report = pipeline.regulations(load_sources(), config.seasons, args.code, args.season)
        else:
            report = pipeline.reparse(args.failed_only, args.season, args.event)
    finally:
        pipeline.conn.close()
    if args.command == "regulations":
        print(
            f"run {report.run_id}: {len(report.issues)} issues loaded, {report.new_docs} new, "
            f"{report.failed_docs} failed, {sum(len(i['warnings']) for i in report.issues)} "
            f"warnings, {len(report.changed_back)} articles changed and changed back"
        )
        print_citations(report)
        return 0
    print(
        f"run {report.run_id}: {report.new_docs} new, {report.failed_docs} failed, "
        f"{len(report.skipped_titles)} skipped, {len(report.unmatched_events)} unmatched events, "
        f"{len(report.unread_reviews)} unread reviews, {len(report.to_download)} to download"
    )
    if report.citations:  # --dry-run resolves nothing
        print_citations(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
