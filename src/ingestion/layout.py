"""Regulation PDF to clean lines of text, with `pdfplumber` (spec 03, step 7).

`pypdf`, used for the decisions, returns struck-out wording as if it were in force and mixes the
columns. Here each page goes through these steps:

1. Characters with a thin filled bar or a line across their middle are dropped: that is how the
   FIA marks repealed text. An underline or a table border runs lower and does not count.
2. Page headers and footers are dropped: text near the top or bottom edge that repeats, numbers
   aside, on many pages.
3. For the Code and its appendices, only the right half is kept: the English column.
4. Broken ligatures, hyphens and bullets get one spelling, so that the same article has the same
   hash in two issues made with different tools.

A line keeps its position, size and weight: the parsers tell a heading from a cross-reference with
them. `join` turns lines into the text of an article.

`read_boxes` reads a document that is a table, the penalty guidelines, box by box.
"""

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from io import BytesIO

import pdfplumber
from pypdf import PdfReader

BAR_HEIGHT = 2.5  # points; a thicker rectangle is a box or a highlight
MIDDLE = (0.2, 0.72)  # where a strike crosses a character, from its top (0) to its bottom (1)
EDGE = 0.1  # share of the page height, at the top and at the bottom, where headers live
SAME_LINE = 3  # points between the baselines of two characters of one line
ANONYMOUS = "CIDFont+"  # the name of a font that lost its own
FF_WIDTH = (0.603, 0.67)  # of the `ff` of Aptos, regular and bold, in font sizes
_CALIBRI = {"-": (0.557, "ti"), "0": (0.616, "ft")}  # a real `-` has 0.306, a real `0` 0.507
SEGMENT_GAP = 12  # points; a wider gap separates two pieces of a header

# Section B issue 08 writes `ff` as `o`icial`, `turned o``, `O=icial` and `OWicial`
_LIGATURE = re.compile(r"(?<=[A-Za-z])`|(?<=[A-Za-z])=(?=[A-Za-z])|(?<=\bO)W(?=ici)")
_HYPHENS = str.maketrans({"\u2010": "-", "\u2011": "-", "\u00ad": None})
_BULLETS = str.maketrans({"\uf0a7": "•", "\uf0b7": "•", "▪": "•", "\uf02d": "−"})
# a page can start with an article: `B#.#.#`, `#.#`, `#)`, `a)`, `ii.` are never headers
_MARKER = re.compile(r"[a-f]?#(?:\.#)+[a-z)]*|#[.)]|[a-z]{1,4}[.)]")
_SPACE_BEFORE = re.compile(r"(?<=\w) (?=[,;.](?:\s|$))")  # left by a struck-out word: `TPC , cars`
_BROKEN_WORD = re.compile(r"(?<=\w)([-/])\n(?=\w)")


@dataclass(frozen=True)
class Line:
    page: int  # from 1
    top: float
    x0: float
    x1: float
    size: float  # of most of its characters
    bold: bool  # its first word is bold
    text: str
    all_bold: bool = False  # every letter is bold: a title and not only its number


@dataclass(frozen=True)
class Layout:
    lines: list[Line]
    struck: int  # characters dropped as struck out
    headers: list[str]  # header and footer texts dropped, numbers as `#`; for the report


@dataclass(frozen=True)
class Box:
    """One row of a table: what lies between two black rules that cross the page."""

    page: int
    cells: list[list[Line]]  # one for each column; a heading across the table has only one


def clean(text: str) -> str:
    """One spelling per character. The same NFKC as `text.normalise`, plus the broken `ff`."""
    text = unicodedata.normalize("NFKC", text.translate(_HYPHENS).translate(_BULLETS))
    return _LIGATURE.sub("ff", text)


def join(lines: list[Line]) -> str:
    """The text of some lines, one per row. A word cut at its hyphen or slash is put together."""
    return _BROKEN_WORD.sub(r"\1", "\n".join(line.text for line in lines))


def _struck(page) -> list[dict]:
    """The visible characters of a page that have a bar across their middle."""
    bars = [
        (shape["x0"], shape["x1"], (shape["top"] + shape["bottom"]) / 2)
        for shape in (*page.rects, *page.lines, *page.curves)
        if shape["bottom"] - shape["top"] <= BAR_HEIGHT and shape["x1"] - shape["x0"] > 1
    ]
    if not bars:
        return []
    found = []
    for char in page.chars:
        height, width = char["bottom"] - char["top"], char["x1"] - char["x0"]
        for x0, x1, y in bars:
            covered = min(x1, char["x1"]) - max(x0, char["x0"])
            if (
                covered > 0.5 * width
                and MIDDLE[0] * height <= y - char["top"] <= MIDDLE[1] * height
            ):
                found.append(char)
                break
    return found


def _rows(chars: list[dict]) -> list[list[dict]]:
    """Characters grouped in lines, from top to bottom, each one from left to right."""
    rows: list[list[dict]] = []
    for char in sorted(chars, key=lambda c: c["bottom"]):
        if rows and char["bottom"] - rows[-1][-1]["bottom"] <= SAME_LINE:
            rows[-1].append(char)
        else:
            rows.append([char])
    return [sorted(row, key=lambda c: c["x0"]) for row in _with_superscripts(rows)]


def _with_superscripts(rows: list[list[dict]]) -> list[list[dict]]:
    """The `th` of `16th` sits higher than its line: put it back when it is smaller than the text
    of the line below and at its height."""
    result: list[list[dict]] = []
    for row in rows:
        if result:
            above = result[-1]
            top, bottom = min(c["top"] for c in above), max(c["bottom"] for c in above)
            line_top, size = min(c["top"] for c in row), max(c["size"] for c in row)
            if max(c["size"] for c in above) < 0.8 * size and bottom - line_top > 0.5 * (
                bottom - top
            ):
                row = result.pop() + row
        result.append(row)
    return result


def _text(row: list[dict]) -> str:
    """The text of a line. A wide gap without a space character is a space too."""
    parts = []
    for previous, char in zip([None, *row], row, strict=False):
        if previous and char["x0"] - previous["x1"] > 0.25 * char["size"]:
            parts.append(" ")
        parts.append(char["text"])
    text = " ".join(clean("".join(parts)).split())
    return _SPACE_BEFORE.sub("", text)


def _segments(row: list[dict]) -> list[list[dict]]:
    """A line cut at its wide gaps: a page number is apart from the text at the same height."""
    segments = [[row[0]]]
    for char in row[1:]:
        if not char["text"].strip():
            continue
        if char["x0"] - segments[-1][-1]["x1"] > SEGMENT_GAP:
            segments.append([])
        segments[-1].append(char)
    return segments


def header_key(text: str) -> str:
    """A header without what changes between pages: numbers, accents and capitals."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"\d+", "#", re.sub(r"\s+", "", text)).lower()


def _headers(pages: list[tuple[float, list[dict]]]) -> tuple[set[int], list[str]]:
    """The ids of the header and footer characters, and their texts."""
    found: list[tuple[str, int, list[dict]]] = []
    for number, (height, chars) in enumerate(pages):
        for inside in (
            lambda c, h=height: c["bottom"] <= EDGE * h,
            lambda c, h=height: c["top"] >= (1 - EDGE) * h,
        ):
            for row in _rows([c for c in chars if inside(c)]):
                found += [
                    (header_key(_text(segment)), number, segment) for segment in _segments(row)
                ]
    on_pages = Counter(key for key, _ in {(key, number) for key, number, _ in found})
    needed = max(3, 0.2 * len(pages))
    repeated = {
        key
        for key, count in on_pages.items()
        if key and count >= needed and not _MARKER.fullmatch(key)
    }
    dropped = {id(char) for key, _, segment in found if key in repeated for char in segment}
    return dropped, sorted(repeated)


def _gutter(pages: list[list[dict]], width: float) -> float:
    """The x between the two columns: the middle of the widest band around the centre of the page
    with the fewest characters. The columns are not always cut at the centre itself."""
    first = int(width / 2) - 25
    crossed = [0] * 50
    for chars in pages:
        for char in chars:
            if char["text"].strip():
                for x in range(
                    max(0, int(char["x0"]) - first), min(50, int(char["x1"]) - first + 1)
                ):
                    crossed[x] += 1
    limit = min(crossed) + 0.02 * max(crossed)
    best = run = (0, 0)
    for x, count in enumerate(crossed):
        run = (run[0], x + 1) if count <= limit else (x + 1, x + 1)
        best = max(best, run, key=lambda r: r[1] - r[0])
    return first + (best[0] + best[1]) / 2


def _bold_files(content: bytes) -> set[str]:
    """The fonts without a real name (`CIDFont+F5`) whose own file says that they are bold."""
    bold, seen = set(), set()
    for page in PdfReader(BytesIO(content)).pages:
        for font in page.get("/Resources", {}).get("/Font", {}).values():
            font = font.get_object()
            name = str(font.get("/BaseFont", "")).lstrip("/")
            if name in seen or not name.startswith(ANONYMOUS):
                continue
            seen.add(name)
            font = font["/DescendantFonts"][0].get_object() if "/DescendantFonts" in font else font
            file = font.get("/FontDescriptor", {}).get("/FontFile2")
            if file is not None and _is_bold_file(file.get_object().get_data()):
                bold.add(name)
    return bold


def _is_bold_file(font: bytes) -> bool:
    """The first bit of `macStyle`, in the `head` table of a TrueType font."""
    for i in range(int.from_bytes(font[4:6])):
        entry = font[12 + 16 * i : 28 + 16 * i]
        if entry[:4] == b"head":
            start = int.from_bytes(entry[8:12])
            return bool(int.from_bytes(font[start + 44 : start + 46]) & 1)
    return False


def _repair_fonts(chars: list[dict], content: bytes) -> None:
    """Correct, in place, what some fonts say wrongly.

    - Bold: a font without a real name takes it from its file (the Code of 2025).
    - `ff`: the Aptos of some 2026 issues writes it as another letter (`agect`, `OUicials`), which
      keeps the width of the `ff` and not its own. `ti` and `ft` of Calibri are the same case
      (`a0er`, `Ar-cle`).
    """
    if any(char["fontname"].startswith(ANONYMOUS) for char in chars):
        bold = _bold_files(content)
        for char in chars:
            if char["fontname"] in bold:
                char["fontname"] += "-Bold"
    widths: dict[tuple[str, str], Counter] = defaultdict(Counter)
    letters = []
    for char in chars:
        family = char["fontname"].rpartition("+")[2]
        if family.startswith("Calibri") and char["text"] in _CALIBRI:
            width, ligature = _CALIBRI[char["text"]]
            if abs((char["x1"] - char["x0"]) / char["size"] - width) < 0.01:
                char["text"] = ligature
        if family.startswith("Aptos") and len(char["text"]) == 1 and char["text"].isalpha():
            width = (char["x1"] - char["x0"]) / char["size"]
            widths[family, char["text"]][round(width, 2)] += 1
            letters.append((char, family, width))
    for char, family, width in letters:
        usual = widths[family, char["text"]].most_common(1)[0][0]
        if abs(width - usual) > 0.03 and abs(width - FF_WIDTH["Bold" in family]) < 0.01:
            char["text"] = "ff"


def read(content: bytes, english_column: bool = False) -> Layout:
    """The clean lines of a PDF, in reading order."""
    pages: list[tuple[float, list[dict]]] = []
    struck, width = 0, 0.0
    with pdfplumber.open(BytesIO(content)) as pdf:
        for page in pdf.pages:
            gone = _struck(page)
            struck += sum(bool(char["text"].strip()) for char in gone)
            ids = {id(char) for char in gone}
            pages.append((page.height, [c for c in page.chars if id(c) not in ids]))
            width = page.width
            page.close()
    _repair_fonts([char for _, chars in pages for char in chars], content)
    dropped, headers = _headers(pages)
    left = _gutter([chars for _, chars in pages], width) if english_column else 0
    lines = []
    for number, (_, chars) in enumerate(pages, start=1):
        kept = [c for c in chars if id(c) not in dropped and (c["x0"] + c["x1"]) / 2 > left]
        for row in _rows(kept):
            while row and not row[0]["text"].strip():
                row = row[1:]
            if not row:
                continue
            lines.append(
                Line(
                    page=number,
                    top=round(row[0]["top"], 1),
                    x0=round(row[0]["x0"], 1),
                    x1=round(row[-1]["x1"], 1),
                    size=Counter(round(c["size"], 1) for c in row).most_common(1)[0][0],
                    bold="bold" in row[0]["fontname"].lower(),
                    text=_text(row),
                    all_bold=all("bold" in c["fontname"].lower() for c in row if c["text"].strip()),
                )
            )
    return Layout(lines, struck, headers)


def _is_black(shape: dict) -> bool:
    colour = shape.get("non_stroking_color")
    values = colour if isinstance(colour, (tuple, list)) else (colour,)
    return bool(values) and all(value == 0 for value in values)


def _merged(values: list[float]) -> list[float]:
    """Sorted positions, with those of one thick or doubled rule taken once."""
    result: list[float] = []
    for value in sorted(values):
        if not result or value - result[-1] > 2:
            result.append(value)
    return result


def _note_marks(row: list[dict]) -> list[dict]:
    """`environment2` with a small raised 2 becomes `environment [Note 2]`."""
    size = max(char["size"] for char in row)
    return [
        {**char, "text": f" [Note {char['text']}] "}
        if char["text"].isdigit() and char["size"] < 0.8 * size
        else char
        for char in row
    ]


def _cell(chars: list[dict], page: int) -> list[Line]:
    lines = []
    for row in _rows(chars):
        if text := _text(_note_marks(row)):
            visible = [char for char in row if char["text"].strip()]
            bold = ["bold" in char["fontname"].lower() for char in visible]
            lines.append(
                Line(
                    page=page,
                    top=round(visible[0]["top"], 1),
                    x0=round(visible[0]["x0"], 1),
                    x1=round(visible[-1]["x1"], 1),
                    size=round(visible[0]["size"], 1),
                    bold=bold[0],
                    text=text,
                    all_bold=all(bold),
                )
            )
    return lines


def read_boxes(content: bytes) -> list[Box]:
    """The rows of the tables of a PDF whose rows are separated by black rules.

    The cells of the file are smaller than what one sees, one for each line of text, so only the
    black rules count: those that cross the table, and the vertical ones between two of them."""
    boxes = []
    with pdfplumber.open(BytesIO(content)) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            black = [rect for rect in page.rects if _is_black(rect)]
            flat = [r for r in black if r["bottom"] - r["top"] <= BAR_HEIGHT]
            tall = [r for r in black if r["x1"] - r["x0"] <= BAR_HEIGHT]
            struck = {id(char) for char in _struck(page)}
            chars = [char for char in page.chars if id(char) not in struck]
            rules = []
            for y in _merged([r["top"] for r in flat]):
                pieces = [r for r in flat if abs(r["top"] - y) <= 2]
                if sum(r["x1"] - r["x0"] for r in pieces) > 0.8 * page.width:
                    rules.append(y)
            for top, bottom in zip(rules, rules[1:], strict=False):
                edges = _merged(
                    [r["x0"] for r in tall if r["top"] < bottom - 3 and r["bottom"] > top + 3]
                )
                inside = [c for c in chars if top <= (c["top"] + c["bottom"]) / 2 < bottom]
                cells = [
                    _cell([c for c in inside if x0 <= (c["x0"] + c["x1"]) / 2 < x1], number)
                    for x0, x1 in zip(edges, edges[1:], strict=False)
                ]
                if any(cells):
                    boxes.append(Box(number, cells))
            page.close()
    return boxes
