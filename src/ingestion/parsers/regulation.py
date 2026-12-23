"""F1 regulations to a tree of articles (spec 03, step 8).

Two formats: the Sporting Regulations of 2022 to 2025 (`34)`, `34.14`, `a)`, `i)`) and the
Sections of 2026 (`ARTICLE B1:`, `B1.6`, `B1.6.2`, `a.`, `i.`). Both go through the same rules:

- A heading is bold, starts at the left margin and its number is higher than the previous one.
  A cross-reference at the start of a line fails at least one of the three.
- A letter or roman numeral opens a child when it follows the previous one of its list. What has
  no canonical reference (a numeral with no letter above it, a third level, a second list with the
  same letters) stays as text of the article that contains it.
- Any other line belongs to the deepest open level it is indented under, so text that goes on
  after a list returns to the parent.
- The table of contents and the appendices give no article. The notes that say which committee
  looks after an article are not part of its text.

- Articles numbered like the next section (`B3.4.1` to `B3.4.3` under `B3.3`, before the title of
  `B3.4`: a misprint of Section B, issue 04) take the number of the title they are under.

Skipped numbers and doubtful lines are not guessed: they go to `notes`, for the report.
"""

import re
from collections import Counter
from dataclasses import dataclass, field, replace

from src.common import refs
from src.ingestion.layout import Layout, Line, join

MARGIN = 8  # points around the left margin where a heading can start
INDENT = 6  # points to the right of a marker where its text starts, at least
STRAY = 15  # points a letter can be away from the column of the letters
PARAGRAPH = 1.55  # line pitch, in font sizes, from which a line opens a new paragraph
TITLE_WORDS = 14

_MARKER = re.compile(r"([a-z]|[ivx]+)[.)](?:\s+|$)")
_LETTERS = list("abcdefghijklmnopqrstuvwxyz")
_ROMANS = "i ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx".split()
_APPENDIX = re.compile(r"APPENDIX\s+[A-F]?\d+\b")
_SPACED = re.compile(r"^(\d+\.) (?=\d+ )")  # `5. 4 The distance`, in issue 3 of 2024
_BARE = re.compile(r"(\d+) ([A-Z][A-Z -]+)$")  # `40 PRE-SPRINT AND PRE-RACE PARC FERME`
_ENDS_IN_PAGE = re.compile(r"\s\d{1,3}$")
_FIRST = re.compile(r"ARTICLE\s+[A-F]?1\s*:")
_NOTE = re.compile(r"(?:Advisory Committee|Governance)\s*:")


@dataclass(frozen=True)
class Article:
    ref: str
    parent_ref: str | None
    title: str | None
    text: str
    page: int  # where it starts


@dataclass(frozen=True)
class Parsed:
    articles: list[Article]
    notes: list[str]


@dataclass
class _Open:
    """An article while its lines are being read."""

    ref: str
    parent_ref: str | None
    page: int
    x0: float  # of its number or marker
    title: str | None = None
    lines: list[Line] = field(default_factory=list)
    last: str = ""  # marker of its last child
    closed: bool = False  # a second list has started: its markers are text


def _parent(ref: str) -> str | None:
    return ref.rpartition(".")[0] or None


def _number(ref: str) -> tuple[int, ...]:
    return tuple(int(part) for part in ref.lstrip("ABCDEF").split("."))


def _is_contents(lines: list[Line]) -> bool:
    ends = sum(bool(_ENDS_IN_PAGE.search(line.text)) for line in lines)
    return len(lines) >= 3 and ends > 0.6 * len(lines)


def body(layout: Layout) -> list[Line]:
    """The lines between the table of contents and the first appendix."""
    pages: dict[int, list[Line]] = {}
    for line in layout.lines:
        pages.setdefault(line.page, []).append(line)
    lines = [line for page in pages.values() if not _is_contents(page) for line in page]
    # contents with few numbers in a page (issue 3 of 2022): `ARTICLE 1:` comes twice, and between
    # the two there is no `1.1`
    starts = [i for i, line in enumerate(lines) if line.bold and _FIRST.match(line.text)][:2]
    if len(starts) == 2:
        between = lines[slice(*starts)]
        if not any(line.bold and re.match(r"[A-F]?1\.1\b", line.text) for line in between):
            lines = lines[starts[1] :]
    result = []
    for line in lines:
        if line.bold and _APPENDIX.match(line.text):
            break
        result.append(line)
    return result


def _without_notes(lines: list[Line]) -> list[Line]:
    kept, in_note = [], False
    for line in lines:
        small = line.size < 10
        in_note = bool(_NOTE.match(line.text)) or (in_note and small and not line.bold)
        if not in_note:
            kept.append(line)
    return kept


def _same_paragraph(previous: Line, line: Line) -> bool:
    return line.page == previous.page and 0 <= line.top - previous.top <= PARAGRAPH * line.size


def _heading(code: str, line: Line) -> tuple[str, str] | None:
    return refs.f1_heading(code, _SPACED.sub(r"\1", line.text) if line.bold else line.text)


class _Reader:
    def __init__(self, code: str, margin: float, letters: float):
        self.code, self.margin, self.letters = code, margin, letters
        self.done: list[_Open] = []
        self.open: list[_Open] = []  # the article, its letter and its numeral
        self.notes: list[str] = []
        self.previous: tuple[int, ...] = ()
        self.ahead: Counter[tuple[int, ...]] = Counter()  # the headings not read yet
        self.misprint = False

    def start(self, ref: str, parent_ref: str | None, line: Line, rest: str) -> None:
        article = _Open(ref, parent_ref, line.page, line.x0)
        if rest:
            article.lines.append(replace(line, text=rest))
        self.done.append(article)
        self.open.append(article)

    def heading(self, line: Line) -> bool:
        found = _heading(self.code, line)
        bare = _BARE.match(line.text) if line.all_bold and self.previous else None
        if bare and int(bare[1]) == self.previous[0] + 1 and "ARTICLE" not in line.text:
            found = bare[1], bare[2]
        if not found or not line.bold or abs(line.x0 - self.margin) > MARGIN:
            return False
        ref, rest = found
        number = _number(ref)
        self.ahead[number] -= 1
        if printed := self._under_the_title(number):
            self.notes.append(f"p{line.page}: {ref} is under another title, read as {printed}")
            ref, number = printed, _number(printed)
        if number <= self.previous:
            self.notes.append(f"p{line.page}: {ref} after a higher number, read as text")
            return False
        if not self._next(number):
            before = ".".join(map(str, self.previous)) or "the start"
            self.notes.append(f"p{line.page}: gap between {before} and {ref}")
        self.previous = number
        self.open = []
        if rest.startswith(("a) ", "a. ")):  # `23.7 a) At each Competition`: no text of its own
            self.start(ref, _parent(ref), line, "")
            self.marker(replace(line, x0=self.letters, text=rest))
        else:
            self.start(ref, _parent(ref), line, rest)
        return True

    def _under_the_title(self, number: tuple[int, ...]) -> str | None:
        """The reference that a misprinted number should have, or None if it is right."""
        before = self.previous
        if len(number) != 3:
            self.misprint = False
        elif len(before) == 2:
            following = (before[0], before[1] + 1)
            self.misprint = number == (*following, 1) and self.ahead[following] > 0
        if not self.misprint:
            return None
        letter = self.done[-1].ref.rstrip("0123456789.abcdefghijklmnopqrstuvwxyz")
        return letter + ".".join(map(str, (before[0], before[1], number[2])))

    def _next(self, number: tuple[int, ...]) -> bool:
        before = self.previous
        if len(number) > len(before):
            return number == (*before, 1) or not before and number == (1,)
        return number == (*before[: len(number) - 1], before[len(number) - 1] + 1)

    def marker(self, line: Line) -> bool:
        m = _MARKER.match(line.text)
        if not m or not self.open or line.x0 < self.margin + INDENT:
            return False
        marker, rest = m[1], line.text[m.end() :]
        article, letter, numeral = (*self.open, None, None)[:3]
        if numeral and line.x0 > numeral.x0 + INDENT:
            return False  # a third level
        # `h)` with its numerals i) to vii), then the letter `i)`: a little indented in 2024
        letter_i = (
            letter
            and marker == "i"
            and article.last == "h"
            and letter.last
            and abs(line.x0 - self.letters) <= STRAY
        )
        if letter and line.x0 > letter.x0 + INDENT and marker in _ROMANS and not letter_i:
            parent, order, ref = letter, _ROMANS, f"{letter.ref}.{marker}"
        elif abs(line.x0 - self.letters) <= STRAY and marker in _LETTERS:
            parent, order, ref = article, _LETTERS, f"{article.ref}{marker}"
            line = replace(line, x0=self.letters)
        else:
            return False
        position = order.index(marker)
        expected = order.index(parent.last) + 1 if parent.last else 0
        if parent.closed or not expected <= position <= expected + (3 if parent.last else 0):
            # another list with the same letters: its references would be repeated
            parent.closed = parent.closed or (position == 0 and bool(parent.last))
            self.notes.append(f"p{line.page}: marker {marker} in {parent.ref}, read as text")
            return False
        if position != expected:
            self.notes.append(
                f"p{line.page}: gap between {parent.last} and {marker} in {parent.ref}"
            )
        parent.last = marker
        self.open = self.open[: self.open.index(parent) + 1]
        self.start(ref, parent.ref, line, rest)
        return True

    def text(self, line: Line) -> None:
        if not self.open:
            return
        while len(self.open) > 1 and line.x0 <= self.open[-1].x0 + INDENT:
            self.open.pop()
        self.open[-1].lines.append(line)


def _split_title(titled: tuple[int, ...], article: _Open) -> None:
    """Move the title from the lines of an article to `title`."""
    level = len(_number(article.ref)) if article.ref[-1].isdigit() else 0
    if level not in titled or not article.lines:
        return
    first = [article.lines[0]]
    for line in article.lines[1:]:
        if not _same_paragraph(first[-1], line) or (level < 3 and not line.all_bold):
            break
        first.append(line)
    title = " ".join(join(first).split())
    if level == 3 and (title[-1] in ".:;," or len(title.split()) > TITLE_WORDS):
        return
    article.title = title.rstrip(" :")
    article.lines = article.lines[len(first) :]


def parse(layout: Layout, code: str) -> Parsed:
    """The articles of an issue, in the order of the document. Raises ValueError without any."""
    lines = _without_notes(body(layout))
    headings = [li for li in lines if li.bold and _heading(code, li)]
    if not headings:
        raise ValueError("No article heading found")
    letters = Counter(line.x0 for line in lines if re.match(r"[a-h][.)]\s", line.text))
    margin = Counter(line.x0 for line in headings).most_common(1)[0][0]
    # the levels with a title: all, or only the first one in the format of `34)` and `34.14`
    titled = (1, 2, 3) if any(li.text.startswith("ARTICLE") for li in headings) else (1,)
    reader = _Reader(code, margin, letters.most_common(1)[0][0] if letters else margin + 28)
    reader.ahead.update(_number(_heading(code, line)[0]) for line in headings)
    for line in lines:
        if not reader.heading(line) and not reader.marker(line):
            reader.text(line)
    articles = []
    for article in reader.done:
        _split_title(titled, article)
        text = join(article.lines) or article.title
        if not text:
            text = ""  # `23.7 a) At each Competition`: only its children have text
        articles.append(Article(article.ref, article.parent_ref, article.title, text, article.page))
    known = {article.ref for article in articles}
    if len(known) != len(articles):
        raise ValueError("An article appears twice")
    for article in articles:
        if article.parent_ref and article.parent_ref not in known:
            reader.notes.append(
                f"p{article.page}: {article.ref} has no parent {article.parent_ref}"
            )
    return Parsed(articles, reader.notes)
