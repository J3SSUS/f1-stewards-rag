"""Writes documents to the database: one document per transaction, with every child row.

- `store_document` inserts a downloaded document, its decision (cars, citations) and its outgoing
  links. `reparse` goes through `store_parse`, which updates in place: the decision keeps its
  `decision_id` (`on conflict (doc_id) do update`), and the children are replaced.
- `store_recalled` never inserts the same recalled entry twice (matched by event and title), and
  turns a published row of the same event and number into `recalled`, keeping its file data.
- `fill_link_targets` and `store_outcomes` run at the end of every run. Both write only the rows
  whose value changes, so a second run over the same window changes nothing.
"""

from dataclasses import dataclass, field
from datetime import datetime

from src.ingestion.fia_site import ListedDocument
from src.ingestion.parsers.decision import Car


@dataclass
class DecisionRow:
    doc_number: int
    fields: dict[str, str]
    penalty_type: str
    penalty_value: int | None
    penalty_points: int | None
    penalty_suspended: bool
    cars: list[Car]
    citations: list[tuple[str, str]]


@dataclass(frozen=True)
class LinkRow:
    relation: str
    to_event_id: int
    to_doc_number: int


@dataclass
class Parsed:
    """What the parser made of a document's text."""

    kind: str
    doc_number: int | None
    norm_text: str
    parse_error: str | None = None
    decision: DecisionRow | None = None
    links: list[LinkRow] = field(default_factory=list)


@dataclass(frozen=True)
class Downloaded:
    event_id: int
    listed: ListedDocument
    sha256: str
    fetched_at: datetime
    raw_text: str


# --- documents ------------------------------------------------------------------------------------


def known_urls(conn) -> set[str]:
    return {
        url for (url,) in conn.execute("select url from source_documents where url is not null")
    }


def store_document(conn, downloaded: Downloaded, parsed: Parsed) -> int:
    """Insert one downloaded document and its children in one transaction. Returns its id."""
    listed = downloaded.listed
    with conn.transaction():
        (doc_id,) = conn.execute(
            """insert into source_documents (event_id, kind, title, doc_number, url, sha256,
                   published_at, fetched_at, raw_text, norm_text, parse_error)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning doc_id""",
            (
                downloaded.event_id,
                parsed.kind,
                listed.title,
                parsed.doc_number,
                listed.url,
                downloaded.sha256,
                listed.published_at,
                downloaded.fetched_at,
                downloaded.raw_text,
                parsed.norm_text,
                parsed.parse_error,
            ),
        ).fetchone()
        _children(conn, doc_id, downloaded.event_id, parsed)
    return doc_id


def store_parse(conn, doc_id: int, event_id: int, parsed: Parsed) -> None:
    """`reparse`: update a stored document from a new parse of its text, in one transaction."""
    with conn.transaction():
        conn.execute(
            """update source_documents set kind = %s, doc_number = %s, norm_text = %s,
                   parse_error = %s
               where doc_id = %s and (kind, doc_number, norm_text, parse_error)
                   is distinct from (%s, %s, %s, %s)""",
            (parsed.kind, parsed.doc_number, parsed.norm_text, parsed.parse_error, doc_id)
            + (parsed.kind, parsed.doc_number, parsed.norm_text, parsed.parse_error),
        )
        if parsed.decision is None:
            conn.execute("delete from decisions where doc_id = %s", (doc_id,))
        _children(conn, doc_id, event_id, parsed)


_UPSERT_DECISION = """
    insert into decisions (doc_id, event_id, doc_number, session, incident_time, fact,
        infringement, decision, reason, penalty_type, penalty_value, penalty_points,
        penalty_suspended)
    values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    on conflict (doc_id) do update set
        event_id = excluded.event_id, doc_number = excluded.doc_number,
        session = excluded.session, incident_time = excluded.incident_time,
        fact = excluded.fact, infringement = excluded.infringement,
        decision = excluded.decision, reason = excluded.reason,
        penalty_type = excluded.penalty_type, penalty_value = excluded.penalty_value,
        penalty_points = excluded.penalty_points, penalty_suspended = excluded.penalty_suspended
    returning decision_id
"""


def _children(conn, doc_id: int, event_id: int, parsed: Parsed) -> None:
    conn.execute("delete from document_links where from_doc_id = %s", (doc_id,))
    for link in dict.fromkeys(parsed.links):
        conn.execute(
            """insert into document_links (from_doc_id, relation, to_event_id, to_doc_number)
               values (%s, %s, %s, %s)""",
            (doc_id, link.relation, link.to_event_id, link.to_doc_number),
        )
    d = parsed.decision
    if d is None:
        return
    f = d.fields
    (decision_id,) = conn.execute(
        _UPSERT_DECISION,
        (doc_id, event_id, d.doc_number, f.get("session"), f.get("time"), f.get("fact"))
        + (f.get("infringement"), f["decision"], f.get("reason"), d.penalty_type)
        + (d.penalty_value, d.penalty_points, d.penalty_suspended),
    ).fetchone()
    conn.execute("delete from decision_cars where decision_id = %s", (decision_id,))
    seen = set()
    for car in d.cars:
        if (car.car, car.competitor) not in seen:  # unique (decision_id, car, competitor)
            seen.add((car.car, car.competitor))
            conn.execute(
                """insert into decision_cars (decision_id, car, driver, competitor)
                   values (%s, %s, %s, %s)""",
                (decision_id, car.car, car.driver, car.competitor),
            )
    conn.execute("delete from decision_citations where decision_id = %s", (decision_id,))
    for code, ref in dict.fromkeys(d.citations):
        conn.execute(
            "insert into decision_citations (decision_id, code, ref) values (%s, %s, %s)",
            (decision_id, code, ref),
        )


def store_recalled(conn, event_id: int, listed: ListedDocument, kind: str) -> str | None:
    """Store a recalled entry once. Returns what was done: `inserted`, `recalled` (a published
    row of the same event and number became recalled), or None (already stored)."""
    with conn.transaction():
        seen = conn.execute(
            """select 1 from source_documents
               where event_id = %s and title = %s and status = 'recalled'""",
            (event_id, listed.title),
        ).fetchone()
        if seen:
            return None
        if listed.doc_number is not None:
            row = conn.execute(
                """update source_documents set status = 'recalled'
                   where event_id = %s and doc_number = %s and status = 'published'
                   returning doc_id""",
                (event_id, listed.doc_number),
            ).fetchone()
            if row:
                return "recalled"
        conn.execute(
            """insert into source_documents (event_id, kind, status, title, doc_number,
                   published_at)
               values (%s, %s, 'recalled', %s, %s, %s)""",
            (event_id, kind, listed.title, listed.doc_number, listed.published_at),
        )
    return "inserted"


# --- end of run ---------------------------------------------------------------------------------


def fill_link_targets(conn) -> int:
    """Point every link at its target once the target is loaded. Returns the links changed."""
    return conn.execute(
        """update document_links l set to_doc_id = t.doc_id
           from (select distinct on (event_id, doc_number) event_id, doc_number, doc_id
                 from source_documents where doc_number is not null
                 order by event_id, doc_number, (status = 'published') desc, doc_id) t
           where t.event_id = l.to_event_id and t.doc_number = l.to_doc_number
             and l.to_doc_id is distinct from t.doc_id"""
    ).rowcount


def reviews(conn) -> list[tuple]:
    """Every stored review: doc_id, season, event name, number, published_at, norm_text, and the
    loaded decisions it `reviews`."""
    return conn.execute(
        """select d.doc_id, e.season, e.name, d.doc_number, d.published_at, d.norm_text,
                  coalesce(array_agg(l.to_doc_id) filter (
                      where l.relation = 'reviews' and l.to_doc_id is not null), '{}')
           from source_documents d
           join events e using (event_id)
           left join document_links l on l.from_doc_id = d.doc_id
           where d.kind = 'right_of_review' and d.status = 'published'
           group by d.doc_id, e.season, e.name
           order by d.doc_id"""
    ).fetchall()


def store_outcomes(conn, status: dict[int, tuple[str, int | None]]) -> int:
    """Write `outcome_status` and `outcome_doc_id`: the given ones, and `in_force` for every other
    decision. Returns the decisions changed."""
    changed = 0
    with conn.transaction():
        for doc_id, (outcome, by) in status.items():
            changed += conn.execute(
                """update decisions set outcome_status = %s, outcome_doc_id = %s
                   where doc_id = %s and (outcome_status, outcome_doc_id)
                       is distinct from (%s, %s::bigint)""",
                (outcome, by, doc_id, outcome, by),
            ).rowcount
        changed += conn.execute(
            """update decisions set outcome_status = 'in_force', outcome_doc_id = null
               where outcome_status <> 'in_force' and not (doc_id = any(%s))""",
            (list(status),),
        ).rowcount
    return changed
