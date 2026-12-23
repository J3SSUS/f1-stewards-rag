"""The International Sporting Code and its Appendices L and H to articles (spec 03, step 9).

`layout.read` has already kept the English column only. What is read of each document:

- the Code: everything, down to `12.2.1.c` and `2.3.6.a.i`;
- Appendix L: Chapters III and IV;
- Appendix H: Article 2.

The appendices end with the changes for later years, which repeat the same numbers: reading stops
before `MODIFICATIONS FOR 2027`.

A heading is a bold number higher than the previous one. The Code numbers its letters (`12.2.1.c`);
in the appendices they are markers (`c)`) that must follow the previous one. Their text is not
always indented, so it goes back to the article only when the list hangs its lines and one does not.

Some numbers are missing in the Code: it has `14.1.1` and no `14.1`. No article is made up for them,
and the parent is the nearest level above that exists.

The tables of the appendices run across both columns, and cutting the page leaves pieces of French
in them. They are in small type and are dropped, with a note.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace

from src.common import refs
from src.ingestion.layout import Layout, Line, join
from src.ingestion.parsers.regulation import Article, Parsed

CODE, APPENDIX_L, APPENDIX_H = "Code", "Appendix L", "Appendix H"

TABLE_SIZE = 8.5  # points; the text of the three documents is 10
HANGING = 6  # points between a marker and its text, at least, in a list that hangs its lines
PARAGRAPH = 1.55  # line pitch, in font sizes, from which a line opens a new paragraph
TITLE_WORDS = 14

_HEADING = re.compile(
    r"(?:ARTICLE\s+)?(\d+(?:\.\d+)*)(?:\.([a-z])(?:\.([ivx]+))?)?\.?(?:\s+[–-])?(?:\s+(.*)|$)"
)
_MARKER = re.compile(r"([a-z])\)\s+(.*)")
_CHAPTER = re.compile(r"CHAPTER\s+([IVX]+)\b")
_LATER = re.compile(r"MODIFICATIONS\s+FOR\s+20\d\d")
_LETTERS = "abcdefghijklmnopqrstuvwxyz"
_ROMANS = "i ii iii iv v vi vii viii ix x xi xii xiii xiv xv".split()
_SPACED = re.compile(r"\d[\d .]*\d(?=\s)")  # `1 5 . 5.3 Subject to`


@dataclass
class _Open:
    """An article while its lines are being read."""

    ref: str
    line: Line
    parent_ref: str | None = None
    lines: list[Line] = field(default_factory=list)
    last: str = ""  # its last letter
    hangs: bool | None = None  # its letters hang their lines; None until one shows it


def _chapter_lines(layout: Layout) -> Iterator[tuple[str, Line]]:
    """The lines of Chapters III and IV of Appendix L, with the start of their references."""
    chapter = None
    for line in layout.lines:
        if line.bold and line.size > TABLE_SIZE:
            if _LATER.match(line.text):
                return
            if m := _CHAPTER.match(line.text):
                chapter = m[1]
                continue
        if chapter in ("III", "IV"):
            yield f"{APPENDIX_L}, Chapter {chapter}, ", line


def _article_2_lines(layout: Layout) -> Iterator[tuple[str, Line]]:
    """The lines of Article 2 of Appendix H, with the start of their references."""
    inside = False
    for line in layout.lines:
        if line.bold and line.size > TABLE_SIZE:
            if _LATER.match(line.text):
                return
            if m := re.match(r"ARTICLE\s+(\d+)\b", line.text):
                inside = m[1] == "2"
        if inside:
            yield f"{APPENDIX_H}, ", line


def _same_paragraph(previous: Line, line: Line) -> bool:
    return line.page == previous.page and 0 <= line.top - previous.top <= PARAGRAPH * line.size


class _Reader:
    def __init__(self, section: str):
        self.section = section
        self.prefix = ""
        self.done: list[_Open] = []
        self.article: _Open | None = None
        self.letter: _Open | None = None
        self.previous: tuple[int, ...] = ()
        self.name = ""  # of the previous heading, for the notes
        self.notes: list[str] = []

    def start(self, ref: str, line: Line, rest: str) -> _Open:
        opened = _Open(ref, line)
        if rest:
            opened.lines.append(replace(line, text=rest))
        self.done.append(opened)
        return opened

    def heading(self, prefix: str, line: Line, following: Line | None) -> bool:
        text = line.text
        if line.bold and (spaced := _SPACED.match(text)) and " " in spaced[0]:
            text = spaced[0].replace(" ", "") + text[spaced.end() :]
        m = _HEADING.match(text)
        if not m or (m[2] and self.section != CODE) or (m[3] and m[3] not in _ROMANS):
            return False
        number, letter, numeral, rest = m[1], m[2] or "", m[3] or "", m[4] or ""
        # letters and numerals come after the number they belong to, as 1, 2, 3...
        order = tuple(int(part) for part in number.split("."))
        order += (_LETTERS.index(letter) + 1,) if letter else ()
        order += (_ROMANS.index(numeral) + 1,) if numeral else ()
        before = self.previous if prefix == self.prefix else ()
        expected = self._is_next(order, before)
        if not line.bold and not (expected and following and following.all_bold):
            return False
        if order == before and self.article and not self.letter:
            # `ARTICLE 13.1 RIGHT TO PROTEST`, then `13.1 The right to protest`
            self.article.lines.append(replace(line, text=rest))
            return True
        name = number + (f".{letter}" if letter else "") + (f".{numeral}" if numeral else "")
        if order <= before:
            self.notes.append(f"p{line.page}: {name} after a higher number, read as text")
            return False
        if not expected:
            self.notes.append(f"p{line.page}: gap between {self.name or 'the start'} and {name}")
        self.prefix, self.previous, self.name = prefix, order, name
        ref = f"{prefix}Article {number}" + (f" {letter})" if letter else "")
        ref += f" {numeral})" if numeral else ""
        self.article = self.start(refs.canonical(refs.ISC, ref), line, rest)
        self.letter = None
        return True

    @staticmethod
    def _is_next(order: tuple[int, ...], before: tuple[int, ...]) -> bool:
        if len(order) > len(before):
            return order == (*before, 1)
        return order == (*before[: len(order) - 1], before[len(order) - 1] + 1)

    def marker(self, line: Line) -> bool:
        m = _MARKER.match(line.text)
        if not m or not self.article or self.section == CODE:
            return False
        article, letter = self.article, m[1]
        position = _LETTERS.index(letter)
        expected = _LETTERS.index(article.last) + 1 if article.last else 0
        if position != expected:
            self.notes.append(f"p{line.page}: letter {letter} in {article.ref}, read as text")
            return False
        article.last = letter
        self.letter = self.start(f"{article.ref} {letter})", line, m[2])
        return True

    def text(self, line: Line) -> None:
        if not self.article:
            return
        if self.letter and not line.all_bold:
            hanging = line.x0 > self.letter.line.x0 + HANGING
            if self.article.hangs is None:
                self.article.hangs = hanging
            elif self.article.hangs and not hanging:
                self.letter = None
        (self.letter or self.article).lines.append(line)


def _above(ref: str) -> str | None:
    """The reference one level above, or None for a whole article."""
    if ref.endswith(")"):
        return ref.rpartition(" ")[0]
    start, _, number = ref.rpartition(" ")
    return f"{start} {number.rpartition('.')[0]}" if "." in number else None


def _split_title(article: _Open, has_children: bool) -> tuple[str | None, list[Line]]:
    """The title of an article and the rest of its lines."""
    if not article.lines:
        return None, []
    first = [article.lines[0]]
    # `2.8.5.2 "Themed" medical and rescue`: the quotes are not bold, the rest of the title is
    bold = first[0].all_bold or (not first[0].bold and article.lines[1:2] and _bold(article))
    for line in article.lines[1:]:
        label = line.text[0].isupper() and line.text.endswith(":")  # `At Race Control:`
        in_bold = line.all_bold or (line.bold and line.text[0].islower())
        if not _same_paragraph(first[-1], line) or (bold and (not in_bold or label)):
            break
        first.append(line)
    rest = article.lines[len(first) :]
    title = " ".join(join(first).split())
    if not bold:
        # only the number is bold: `12.1.2 Limitation period`, with its rules in its letters
        plain = article.ref.endswith(")") or title[-1:] in ".:;,"
        if plain or rest or not has_children or len(title.split()) > TITLE_WORDS:
            return None, article.lines
    return title.rstrip(" :"), rest


def _bold(article: _Open) -> bool:
    return article.lines[1].all_bold and _same_paragraph(*article.lines[:2])


def parse(layout: Layout, section: str) -> Parsed:
    """The articles of an edition, in the order of the document. Raises ValueError without any."""
    if section == APPENDIX_L:
        rows = list(_chapter_lines(layout))
    elif section == APPENDIX_H:
        rows = list(_article_2_lines(layout))
    elif section == CODE:
        rows = [("", line) for line in layout.lines]
    else:
        raise ValueError(f"Unknown section of the ISC: {section}")
    reader = _Reader(section)
    if section != CODE:
        tables = sorted({line.page for _, line in rows if line.size <= TABLE_SIZE})
        rows = [(prefix, line) for prefix, line in rows if line.size > TABLE_SIZE]
        reader.notes += [f"p{page}: table left out" for page in tables]
    for i, (prefix, line) in enumerate(rows):
        following = rows[i + 1][1] if i + 1 < len(rows) else None
        if i and prefix != rows[i - 1][0]:
            reader.article = reader.letter = None  # the title of a chapter can take two lines
        if not reader.heading(prefix, line, following) and not reader.marker(line):
            reader.text(line)
    known = {opened.ref for opened in reader.done}
    if not known:
        raise ValueError("No article heading found")
    if len(known) != len(reader.done):
        raise ValueError("An article appears twice")
    for opened in reader.done:
        above = _above(opened.ref)
        while above and above not in known:
            above = _above(above)
        opened.parent_ref = above
    parents = {opened.parent_ref for opened in reader.done}
    articles = []
    for opened in reader.done:
        title, lines = _split_title(opened, opened.ref in parents)
        text = join(lines) or title or ""  # `ARTICLE 16.4`: neither title nor text
        articles.append(Article(opened.ref, opened.parent_ref, title, text, opened.line.page))
    return Parsed(articles, reader.notes)
