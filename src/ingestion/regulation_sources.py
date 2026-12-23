"""Which regulation issues exist on fia.com, and which ones are loaded (spec 03).

Two pages list them in static HTML: the F1 regulations and the International Sporting Code with
its appendices. The guidelines are on neither: their URLs and dates are in
`config/regulation_sources.json`, checked by hand.

`select` keeps every issue in force on at least one day of its season and gives a reason for each
one it leaves out. The Code states its date of application only inside the PDF, so its editions
come without dates: `set_dates` is run again once they are known.
"""

import html
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse

from pydantic import BaseModel

from src.common import refs
from src.common.config import CONFIG_DIR, load_json_config
from src.ingestion.fetch import absolute_url, cache_path

APPENDIX_L, APPENDIX_H = "Appendix L", "Appendix H"
OUT_OF_SCOPE = "document out of scope"


class Guideline(BaseModel):
    section: str
    season: int
    issue_no: str
    effective_from: date
    url: str
    source: str  # where the date comes from


class RegulationSources(BaseModel):
    cache_dir: str
    pages: dict[str, str]
    guidelines: list[Guideline]


def load_sources(directory: Path = CONFIG_DIR) -> RegulationSources:
    return load_json_config("regulation_sources", RegulationSources, directory)


@dataclass(frozen=True)
class Listed:
    """One PDF of a regulation page."""

    title: str
    url: str
    published_on: date | None

    @property
    def file_name(self) -> str:
        return unquote(Path(urlparse(self.url).path).name)


@dataclass(frozen=True)
class Issue:
    code: str
    section: str | None
    season: int
    title: str
    url: str
    issue_no: str | None = None  # empty for the Code until its PDF is read
    issued_on: date | None = None  # the document's own date, from the title or the file name
    published_on: date | None = None  # the date listed on the page
    effective_from: date | None = None
    effective_to: date | None = None
    compare_only: bool = False  # Appendix L 2021: read to compare with 2022, never stored

    @property
    def days_apart(self) -> int:
        """Days between the document's own date and the one listed on the page, 0 if one lacks."""
        if self.issued_on is None or self.published_on is None:
            return 0
        return abs((self.published_on - self.issued_on).days)


@dataclass(frozen=True)
class LeftOut:
    title: str
    url: str
    reason: str


@dataclass(frozen=True)
class Selection:
    issues: list[Issue]
    left_out: list[LeftOut]


# --- the pages ---------------------------------------------------------------------------------

_ITEM = re.compile(r'<li class="list-item">(.*?)</li>', re.S)
_HREF = re.compile(r'<a href="([^"]+\.pdf)"', re.I)
_TITLE = re.compile(r'<div class="title">(.*?)</div>', re.S)
_PUBLISHED = re.compile(r'class="date-display-single">\s*(\d\d\.\d\d\.\d\d)\s*<')


def listed(page: str) -> list[Listed]:
    """Every PDF of a regulation page once: the "latest documents" view repeats some."""
    found: dict[str, Listed] = {}
    for item in _ITEM.findall(page):
        href, title = _HREF.search(item), _TITLE.search(item)
        if not href or not title:
            continue
        url = absolute_url(html.unescape(href.group(1)))
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", title.group(1))).split())
        when = _PUBLISHED.search(item)
        published = datetime.strptime(when.group(1), "%d.%m.%y").date() if when else None
        found.setdefault(url, Listed(text, url, published))
    return list(found.values())


# --- what each PDF is --------------------------------------------------------------------------

_SECTION = re.compile(r"FIA (\d{4}) F1 Regulations\W+Section ([A-Z])\b")
_SPORTING = [
    re.compile(r"(?:FIA )?(\d{4}) Formula 1 Sporting Regulations"),
    re.compile(r"Formula 1 - Sporting Regulations - (\d{4})"),
]
_CODE = [
    re.compile(r"(\d{4}) International Sporting Code\b"),
    re.compile(r"International Sporting Code - (\d{4})"),
]
_APPENDIX = re.compile(r"(Appendix [LH]) - (?!Reference).*\b(\d{4})$")
_MARKED_UP = re.compile(r"marked[\s-]*up|track[\s_]changes", re.I)
_ISSUE_NO = re.compile(r"\biss(?:ue)?[\s_]*(\d+)(?:[\s_]*(v\d+)\b)?", re.I)
_ISO_DATE = re.compile(r"(\d{4})-(\d\d)-(\d\d)")
_FRENCH_DATE = re.compile(r"publie_le_(\d{1,2})_([a-z]+)_(\d{4})")
_DIGITS_DATE = re.compile(r"published_(\d\d)(\d\d)(\d{4})")
_MONTHS = ("janvier fevrier mars avril mai juin juillet aout septembre octobre novembre").split()


def _dashes(title: str) -> str:
    return re.sub(r"\s*[–—]\s*", " - ", title)


def _appendix_date(file_name: str) -> date | None:
    """`appendix_l_2022_publie_le_7_decembre_2022.pdf`, `appendix_h_2026_published_19102026.pdf`"""
    if m := _FRENCH_DATE.search(file_name):
        day, month, year = m.groups()
        if month.startswith("dec"):  # "decembre", and "december" in 2021
            return date(int(year), 12, int(day))
        if month in _MONTHS:
            return date(int(year), _MONTHS.index(month) + 1, int(day))
    if m := _DIGITS_DATE.search(file_name):
        day, month, year = map(int, m.groups())
        return date(year, month, day)
    return None


def identify(item: Listed) -> Issue | str:
    """The issue a listed PDF is, or the reason why it is not one to load."""
    title = _dashes(item.title)

    def issue(code: str, section: str | None, season: str, **values) -> Issue:
        return Issue(
            code, section, int(season), item.title, item.url, published_on=item.published_on,
            **values,
        )  # fmt: skip

    if m := _APPENDIX.match(title):
        issued = _appendix_date(item.file_name)
        if issued is None:
            return "no edition date in the file name"
        return issue(refs.ISC, m[1], m[2], issue_no=issued.isoformat(), issued_on=issued)
    for pattern in _CODE:
        if m := pattern.match(title):
            if _MARKED_UP.search(title):
                return "marked-up edition"
            return issue(refs.ISC, None, m[1])
    if m := _SECTION.match(title):
        if m[2] not in "AB":
            return OUT_OF_SCOPE
        code, section, season = refs.F1_REGULATIONS, m[2], m[1]
    elif m := next(filter(None, (p.match(title) for p in _SPORTING)), None):
        if re.match(r"\s*PU\b", title[m.end() :]):
            return "power unit sporting regulations"
        code, section, season = refs.F1_SPORTING_REGULATIONS, None, m[1]
    else:
        return OUT_OF_SCOPE
    rest = title[m.end() :]  # 2020 titles have no number, and their file name does
    number = _ISSUE_NO.search(rest) or _ISSUE_NO.search(item.file_name.replace("_", " "))
    day = _ISO_DATE.search(rest) or _ISO_DATE.search(item.file_name)
    if not number or not day:
        return "no issue number or date in the title"
    issue_no = number[1] + (f" {number[2].upper()}" if number[2] else "")
    return issue(code, section, season, issue_no=issue_no, issued_on=date(*map(int, day.groups())))


# --- which ones are loaded ---------------------------------------------------------------------


def _version(issue: Issue) -> tuple[int, int]:
    """`6 V2` -> (6, 2)."""
    number, _, version = issue.issue_no.partition(" V")
    return int(number), int(version or 0)


def set_dates(issues: list[Issue]) -> list[Issue]:
    """`effective_to` of issues whose `effective_from` is known, one code and section at a time.

    It is the day before the next issue, across seasons. An issue without a date of its own yet
    (the Code before its PDF is read) is returned unchanged.
    """
    groups: dict[tuple, list[Issue]] = defaultdict(list)
    result = []
    for issue in issues:
        if issue.effective_from is None or issue.compare_only:
            result.append(issue)
        else:
            groups[issue.code, issue.section].append(issue)
    for (code, section), group in groups.items():
        group.sort(key=lambda i: i.effective_from)
        for issue, following in zip(group, [*group[1:], None], strict=True):
            season_end = date(issue.season, 12, 31)
            end = following.effective_from - timedelta(days=1) if following else None
            if section in (APPENDIX_L, APPENDIX_H):
                end = season_end  # only the last edition of each year is listed
            elif code == refs.F1_SPORTING_REGULATIONS:
                end = min(end or season_end, season_end)
            result.append(replace(issue, effective_to=end))
    return result


def _in_season(issues: list[Issue], left_out: list[LeftOut]) -> list[Issue]:
    """The F1 issues of one code, section and season that are in force on some day of it."""
    first_day = date(issues[0].season, 1, 1)
    latest = {_version(i)[0]: i for i in sorted(issues, key=_version)}
    for issue in issues:
        if issue is not latest[_version(issue)[0]]:
            left_out.append(LeftOut(issue.title, issue.url, "replaced by a later version of it"))
    ordered = sorted(latest.values(), key=lambda i: (i.issued_on, _version(i)))
    kept = []
    for issue, following in zip(ordered, [*ordered[1:], None], strict=True):
        start = max(issue.issued_on, first_day)
        if following and max(following.issued_on, first_day) <= start:
            left_out.append(LeftOut(issue.title, issue.url, "replaced before its season"))
        else:
            kept.append(replace(issue, effective_from=start))
    return kept


def select(items: list[Listed], guidelines: list[Guideline], seasons: list[int]) -> Selection:
    """The issues to load, with their dates in force, and every other PDF with its reason."""
    kept: list[Issue] = []
    left_out: list[LeftOut] = []
    f1: dict[tuple, list[Issue]] = defaultdict(list)
    for item in items:
        issue = identify(item)
        if isinstance(issue, str):
            left_out.append(LeftOut(item.title, item.url, issue))
        elif issue.section == APPENDIX_L and issue.season == min(seasons) - 1:
            kept.append(replace(issue, compare_only=True))
        elif issue.season not in seasons:
            left_out.append(LeftOut(item.title, item.url, "season out of scope"))
        elif issue.section in (APPENDIX_L, APPENDIX_H):
            kept.append(replace(issue, effective_from=date(issue.season, 1, 1)))
        elif issue.code == refs.ISC:
            kept.append(issue)
        else:
            f1[issue.code, issue.section, issue.season].append(issue)
    for group in f1.values():
        kept += _in_season(group, left_out)
    for g in guidelines:
        if g.season in seasons:
            title = f"{g.season} {g.section} guidelines"
            kept.append(
                Issue(
                    refs.GUIDELINES, g.section, g.season, title, g.url, g.issue_no,
                    issued_on=g.effective_from, effective_from=g.effective_from,
                )
            )  # fmt: skip
    return Selection(in_order(set_dates(kept)), left_out)


_APPLICATION = re.compile(
    r"Application\s+from\s+(\d{1,2})\s*(?:st|nd|rd|th)?\s+([A-Z][a-z]+)\s+(\d{4})"
)


def application_date(first_page: str) -> date | None:
    """`Application from 26th June 2026`, on the first page of the Code."""
    m = _APPLICATION.search(first_page)
    return datetime.strptime(" ".join(m.groups()), "%d %B %Y").date() if m else None


def date_the_code(
    issues: list[Issue], first_page: Callable[[Issue], str | None]
) -> tuple[list[Issue], bool]:
    """The issues with the dates of the Code read from its PDFs, and whether all of them are known.

    `first_page` gives the text of the first page, or None when the PDF is not at hand.
    """
    dated, complete = [], True
    for issue in issues:
        if issue.code == refs.ISC and issue.section is None and issue.effective_from is None:
            text = first_page(issue)
            start = application_date(text) if text is not None else None
            complete = complete and start is not None
            if start:
                issue = replace(
                    issue, issue_no=start.isoformat(), issued_on=start, effective_from=start
                )
        dated.append(issue)
    return in_order(set_dates(dated)), complete


def in_order(issues: list[Issue]) -> list[Issue]:
    def key(i: Issue):
        return (i.code, i.section or "", i.season, i.effective_from or i.published_on or date.max)

    return sorted(issues, key=key)


def issue_path(cache_dir: Path, issue: Issue) -> Path:
    """`<cache>/<season>/<code and section>/<original file name>`"""
    return cache_path(cache_dir, issue.season, f"{issue.code} {issue.section or ''}", issue.url)
