"""The stewards' guidelines to articles (spec 03, step 10).

- Driving standards: one article for each lettered section (`Driving Standards, B`). What comes
  before section A and the appendix with the history of the document give no article.
- Penalties: one article for each box of the table (`Penalties, Causing a collision`), with its
  variants inside: "with apparent deliberate or reckless intent" is read next to "Causing a
  collision". The text says, for each session, the penalty and the penalty points that the table
  prints on the same height.

An offence found twice takes the heading of its group: `(Start Procedure)`.
"""

import re
from collections import Counter
from dataclasses import replace

from src.common import refs
from src.ingestion.layout import Box, Layout, Line, join
from src.ingestion.parsers.regulation import Article, Parsed

DRIVING_STANDARDS, PENALTIES = "Driving Standards", "Penalties"

SAME_HEIGHT = 5  # points between a variant and the first line of its penalties
POINTS = "PP"  # the header of the columns with the penalty points

_SECTION = re.compile(r"([A-Z])\.\s+(.+)")
_APPENDIX = re.compile(r"APPENDIX\s+\d+\b")
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_VARIANT = re.compile(r"- |[A-Z0-9].*:$")  # `- Causing a collision with...`, `Next Times:`
# what follows the name of an offence in its cell
_REMARK = re.compile(
    r"\s*(?:Clarification:|Note:|\((?:See |May take|Penalty points|or during|“All )).*"
)
_SENTENCE = re.compile(r"\.\s+(?=[A-Z]).*")
_NOTE_MARK = re.compile(r"\s*\[Note \d\]")


def parse_driving_standards(layout: Layout) -> Parsed:
    """The lettered sections, in order. Raises ValueError without any."""
    sections: list[tuple[str, str, int, list[Line]]] = []
    for line in layout.lines:
        if line.all_bold and _APPENDIX.match(line.text):
            break
        m = _SECTION.match(line.text) if line.all_bold else None
        if m and m[1] == _LETTERS[len(sections)]:
            sections.append((m[1], m[2].rstrip(" :"), line.page, []))
        elif sections:
            sections[-1][3].append(line)
    if not sections:
        raise ValueError("No section found")
    return Parsed(
        [
            Article(
                refs.canonical(refs.GUIDELINES, f"{DRIVING_STANDARDS}, {letter}"),
                None,
                title,
                join(lines) or title,
                page,
            )
            for letter, title, page, lines in sections
        ],
        [],
    )


def _one_line(lines: list[Line]) -> str:
    text = " ".join(join(lines).split())
    return re.sub(r"(?<=\]) (?=[.,;)])", "", text)  # `environment [Note 2] , fine`


def _groups(cell: list[Line]) -> list[list[Line]]:
    """The lines of an offence and of each of its variants."""
    start = cell[0].text.split()[:2]  # `Speeding in the pit lane...`, three times in one box
    groups: list[list[Line]] = [[]]
    for i, line in enumerate(cell):
        if i and (_VARIANT.match(line.text) or line.text.split()[:2] == start):
            groups.append([])
        groups[-1].append(line)
    return groups


def _name(groups: list[list[Line]]) -> str:
    start = groups[0][0].text.split()[:2]
    names = []
    for group in groups:
        if group is groups[0] or group[0].text.split()[:2] == start:
            name = _NOTE_MARK.sub("", _one_line(group)).lstrip("* ")
            names.append(_SENTENCE.sub("", _REMARK.sub("", name)).strip(" .:"))
    return " / ".join(names)


def _ranges(points: list[Line]) -> list[Line]:
    """`0 to` over `3*` is one value for the whole penalty."""
    result: list[Line] = []
    for point in points:
        if result and result[-1].text.endswith(" to"):
            result[-1] = replace(result[-1], text=f"{result[-1].text} {point.text}")
        else:
            result.append(point)
    return result


def _penalty(lines: list[Line], points: list[Line]) -> str:
    """`Reprimand or [points: 0] Grid Place penalty [points: 3*]`, as they stand in the table."""
    points = _ranges(points)
    parts = []
    before = [line for line in lines if not points or line.top < points[0].top - SAME_HEIGHT]
    parts.append(_one_line(before))
    for i, point in enumerate(points):
        until = points[i + 1].top if i + 1 < len(points) else float("inf")
        own = [li for li in lines if point.top - SAME_HEIGHT <= li.top < until - SAME_HEIGHT]
        parts.append(f"{_one_line(own)} [points: {point.text}]")
    return " ".join(part.strip() for part in parts if part.strip())


def _text(box: Box, header: list[str]) -> str:
    offence, article, *sessions = box.cells
    groups = _groups(offence)
    rows = []
    for i, group in enumerate(groups):
        # the first lines of a box can be a little higher than the name of the offence
        top = group[0].top - SAME_HEIGHT if i else 0
        bottom = groups[i + 1][0].top - SAME_HEIGHT if i + 1 < len(groups) else float("inf")
        cells = [[line for line in cell if top <= line.top < bottom] for cell in sessions]
        rows.append(_one_line(group))
        if not i and article:
            same = len({line.text for line in article}) == 1  # printed once for each variant
            rows.append(f"{header[1]}: {_one_line(article[:1] if same else article)}")
        for j, cell in enumerate(cells, start=2):
            if header[j] == POINTS:
                continue
            points = cells[j - 1] if j + 1 < len(header) and header[j + 1] == POINTS else []
            if penalty := _penalty(cell, points):
                rows.append(f"{header[j]}: {penalty}")
    return "\n".join(rows)


def parse_penalties(boxes: list[Box]) -> Parsed:
    """One article for each offence of the tables. Raises ValueError for a repeated reference."""
    header: list[str] = []
    group = ""
    found: list[tuple[str, str, str, int]] = []
    for box in boxes:
        if len(box.cells) == 1:
            group = box.cells[0][0].text if header else ""
        elif box.cells[0] and box.cells[0][0].text == "Offence":
            header = [_NOTE_MARK.sub("", _one_line(cell)) for cell in box.cells]
        elif len(box.cells) != len(header) or not box.cells[0]:
            raise ValueError(f"p{box.page}: a row that does not fit the header of its table")
        else:
            name = _name(_groups(box.cells[0]))
            found.append((name, group.strip(" ."), _text(box, header), box.page))
    if not found:
        raise ValueError("No offence found")
    times = Counter(name for name, *_ in found)
    articles = []
    for name, group, text, page in found:
        ref = f"{PENALTIES}, {name}" + (f" ({group})" if times[name] > 1 else "")
        articles.append(Article(refs.canonical(refs.GUIDELINES, ref), None, name, text, page))
    repeated = [ref for ref, n in Counter(a.ref for a in articles).items() if n > 1]
    if repeated:
        raise ValueError(f"Two offences with the same name: {repeated[0]}")
    return Parsed(articles, [])
