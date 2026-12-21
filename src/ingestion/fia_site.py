"""Reads the season and event pages of fia.com (static HTML, no JavaScript; see E1.2).

- The season selector lists `SEASON <year>` options. The current season links to the
  championship page itself; the others to `.../season/season-<year>-<id>`. Ids are not
  predictable, so they are always read from the page.
- The event selector lists `.../season/season-<year>-<id>/event/<Event Name>` options.
- An event page lists every document as `<li class="document-row ...">` with a title, a link to
  the PDF and the publication time in CET. A recalled document has no link. Some rows wrap the
  title in a field `<div>`, others do not.
"""

import html
import re
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from src.ingestion.fetch import absolute_url

CHAMPIONSHIP_PATH = "/documents/championships/fia-formula-one-world-championship-14"
PARIS = ZoneInfo("Europe/Paris")  # "CET" on the page, with summer time (checked on 5 documents)

_OPTION = re.compile(r'<option value="([^"]*)"[^>]*>([^<]*)</option>')
_ROW = re.compile(r'<li class="document-row[^"]*">(.*?)</li>', re.S)
# Two layouts: the title inside a field wrapper, or directly in the div. The first closing tag
# after the text is the same in both.
_TITLE = re.compile(r'<div class="title">(.*?)</div>', re.S)
_HREF = re.compile(r'<a href="([^"]+)"')
_PUBLISHED = re.compile(r'class="date-display-single">\s*([^<]+?)\s*<')
_NUMBER = re.compile(r"^(?:Recalled\s*-?\s*)?Doc(?:ument)?\.?\s*(\d+)\b", re.I)


@dataclass(frozen=True)
class ListedDocument:
    title: str
    url: str | None  # empty for a recalled document
    published_at: datetime | None
    recalled: bool
    doc_number: int | None  # from the title; 2022 and 2023 titles carry none


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def seasons(page: str) -> dict[int, str]:
    """Season -> path, from the season selector."""
    found = {}
    for value, label in _OPTION.findall(page):
        match = re.fullmatch(r"\s*SEASON\s+(\d{4})\s*", html.unescape(label), re.I)
        if match:
            found[int(match.group(1))] = html.unescape(value)
    return found


def events(page: str) -> list[tuple[str, str]]:
    """(FIA event name, path) of every event in the event selector of a season page."""
    found = []
    for value, label in _OPTION.findall(page):
        value = html.unescape(value)
        if "/event/" in value and (label := _text(label)):
            found.append((label, value))
    return found


def doc_number_from_title(title: str) -> int | None:
    """`DOC 67 - Decision - ... (Document 62)` -> 67: only a number at the start counts."""
    match = _NUMBER.match(title.strip())
    return int(match.group(1)) if match else None


def published_at(text: str) -> datetime | None:
    """`05.09.26 19:15` (Paris time) -> an aware datetime."""
    try:
        return datetime.strptime(text.strip(), "%d.%m.%y %H:%M").replace(tzinfo=PARIS)
    except ValueError:
        return None


def documents(page: str) -> list[ListedDocument]:
    """Every document listed on an event page, in page order."""
    listed = []
    for row in _ROW.findall(page):
        title_match = _TITLE.search(row)
        title = _text(title_match.group(1)) if title_match else ""
        recalled = 'class="recalled-document"' in row
        href = None if recalled else _HREF.search(row)
        when = _PUBLISHED.search(row)
        listed.append(
            ListedDocument(
                title=title,
                url=absolute_url(html.unescape(href.group(1))) if href else None,
                published_at=published_at(when.group(1)) if when else None,
                recalled=recalled,
                doc_number=doc_number_from_title(title),
            )
        )
    return listed
