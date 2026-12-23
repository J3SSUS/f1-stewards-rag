"""Links each citation to the article version in force on the event date (spec 03, step 12).

`resolution` says how much the link can be trusted. The first rule that applies wins:

- `unresolved`: no issue covers the event date, or it has neither the article nor any level above.
- `uncertain`: fia.com lists only the last edition of each year of Appendices L and H. If the
  article is not the same in the edition of the year before, or there is none to compare, nobody
  knows which text was in force that day.
- `parent`: the cited level does not exist, and the link is to the nearest one above.
- `exact`: everything else.

It runs at the end of `regulations`, `backfill` and `reparse`, on every citation, and writes only
the rows that change.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date

from src.common import refs
from src.ingestion.parsers.regulation import Article
from src.ingestion.regulation_sources import APPENDIX_H, APPENDIX_L
from src.ingestion.versions import text_sha256

EXACT, PARENT, UNCERTAIN, UNRESOLVED = "exact", "parent", "uncertain", "unresolved"

# The articles of an edition that is not stored, by section and year: Appendix L 2021
Earlier = Callable[[str, int], Iterable[Article] | None]


@dataclass(frozen=True)
class Link:
    article_id: int | None
    resolution: str
    reason: str | None = None  # of an unresolved one, for the report


@dataclass
class Edition:
    """An issue with the versions it contains: `ref` -> (article_id, text_sha256)."""

    season: int
    start: date
    end: date | None
    articles: dict[str, tuple[int | None, str]] = field(default_factory=dict)


def section_of(code: str, ref: str) -> str | None:
    """The section of `regulation_issues` where an article is."""
    if code == refs.F1_REGULATIONS:
        return ref[0]
    if code == refs.ISC and ref.startswith("Appendix"):
        return ref.partition(",")[0]
    if code == refs.GUIDELINES:
        return ref.partition(",")[0]
    return None


def nearest(edition: Edition, code: str, ref: str) -> str | None:
    """The article, or the nearest level above it that the edition has."""
    level: str | None = ref
    while level and level not in edition.articles:
        level = refs.parent(code, level)
    return level


class Resolver:
    def __init__(self, conn, earlier: Earlier = lambda section, season: None):
        self.earlier = earlier
        self.editions: dict[tuple[str, str | None], list[Edition]] = defaultdict(list)
        self.not_compared: set[tuple[str, int]] = set()  # years without an edition before
        places: dict[int, tuple[tuple[str, str | None], int]] = {}
        for issue_id, code, section, season, start, end in conn.execute(
            """select issue_id, code, section, season, effective_from, effective_to
               from regulation_issues order by effective_from"""
        ):
            group = self.editions[code, section]
            places[issue_id] = ((code, section), len(group))
            group.append(Edition(season, start, end))
        for article_id, ref, sha256, first, last in conn.execute(
            "select article_id, ref, text_sha256, valid_from_issue, valid_to_issue from articles"
        ):
            group, start_at = places[first]
            for edition in self.editions[group][start_at : places[last][1] + 1]:
                edition.articles[ref] = (article_id, sha256)
        self._before: dict[tuple[str, int], Edition | None] = {}

    def link(self, code: str, ref: str, day: date | None) -> Link:
        if day is None:
            return Link(None, UNRESOLVED, "the event has no date")
        section = section_of(code, ref)
        editions = self.editions.get((code, section), [])
        if not editions:
            return Link(None, UNRESOLVED, "no issue of this document is loaded")
        i = bisect_right(editions, day, key=lambda e: e.start) - 1
        if i < 0 or (editions[i].end and editions[i].end < day):
            return Link(None, UNRESOLVED, "no issue covers the event date")
        edition = editions[i]
        found = nearest(edition, code, ref)
        if found is None:
            return Link(None, UNRESOLVED, "the article does not exist in the issue in force")
        article_id, sha256 = edition.articles[found]
        if section in (APPENDIX_L, APPENDIX_H):
            before = self._year_before(section, edition.season)
            # the cited level can also be one that the edition of this year removed
            if (
                before is None
                or nearest(before, code, ref) != found
                or before.articles[found][1] != sha256
            ):
                return Link(article_id, UNCERTAIN)
        return Link(article_id, EXACT if found == ref else PARENT)

    def _year_before(self, section: str, season: int) -> Edition | None:
        key = (section, season)
        if key not in self._before:
            stored = [e for e in self.editions[refs.ISC, section] if e.season == season - 1]
            articles = None if stored else self.earlier(section, season - 1)
            if stored:
                self._before[key] = stored[-1]
            elif articles is not None:
                self._before[key] = Edition(
                    season - 1,
                    date(season - 1, 1, 1),
                    date(season - 1, 12, 31),
                    {a.ref: (None, text_sha256(a.text)) for a in articles},
                )
            else:
                self._before[key] = None
                self.not_compared.add(key)
        return self._before[key]


@dataclass
class Resolved:
    counts: dict[str, int]
    changed: int
    unresolved: list[dict]
    not_compared: list[str]


def resolve_citations(conn, earlier: Earlier = lambda section, season: None) -> Resolved:
    """Resolve every stored citation, in one transaction."""
    with conn.transaction():
        resolver = Resolver(conn, earlier)
        rows = conn.execute(
            """select c.decision_id, c.code, c.ref, c.article_id, c.resolution,
                      e.season, e.name, e.event_date, d.doc_number
               from decision_citations c
               join decisions d using (decision_id) join events e using (event_id)
               order by e.event_date, d.doc_number, c.code, c.ref"""
        ).fetchall()
        counts = dict.fromkeys((EXACT, PARENT, UNCERTAIN, UNRESOLVED), 0)
        changes, unresolved = [], []
        for decision_id, code, ref, article_id, resolution, season, event, day, number in rows:
            link = resolver.link(code, ref, day)
            counts[link.resolution] += 1
            if (link.article_id, link.resolution) != (article_id, resolution):
                changes.append((link.article_id, link.resolution, decision_id, code, ref))
            if link.resolution == UNRESOLVED:
                where = {"season": season, "event": event, "doc_number": number}
                unresolved.append({**where, "code": code, "ref": ref, "reason": link.reason})
        with conn.cursor() as cursor:
            cursor.executemany(
                """update decision_citations set article_id = %s, resolution = %s
                   where decision_id = %s and code = %s and ref = %s""",
                changes,
            )
    not_compared = [f"{section} {season}" for section, season in sorted(resolver.not_compared)]
    return Resolved(counts, len(changes), unresolved, not_compared)
