"""The layout step, on small PDFs written here and on the fixture set of the regulations."""

import hashlib
from functools import cache

import pytest

from src.ingestion.layout import (
    Line,
    _is_bold_file,
    _repair_fonts,
    _text,
    clean,
    join,
    read,
    read_boxes,
)
from tests.ingestion.regulations_corpus import FIXTURES, by_id, fixture_layout

WIDTH, HEIGHT = 595, 842


class Page:
    """A page to draw on. `y` is the distance from the top to the baseline of the text."""

    def __init__(self):
        self.ops = []

    def text(self, x, y, text, size=11, bold=False):
        data = text.encode("cp1252").replace(b"\\", rb"\\")
        data = data.replace(b"(", rb"\(").replace(b")", rb"\)")
        font = "F2" if bold else "F1"
        self.ops.append(f"BT /{font} {size} Tf {x} {HEIGHT - y} Td (".encode() + data + b") Tj ET")
        return self

    def rule(self, x0, x1, y0, y1):
        """A black border of a table, from corner to corner."""
        self.ops.append(f"0 g {x0} {HEIGHT - y1} {x1 - x0} {y1 - y0} re f".encode())
        return self

    def bar(self, x0, x1, y, height=0.6):
        """A thin filled rectangle whose centre is at `y`: a strike, an underline, a border."""
        self.ops.append(
            f"1 0 1 rg {x0} {HEIGHT - y - height / 2} {x1 - x0} {height} re f 0 g".encode()
        )
        return self


def make_pdf(*pages: Page) -> bytes:
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(len(pages)))
    font = "<< /Type /Font /Subtype /Type1 /BaseFont /{} /Encoding /WinAnsiEncoding >>"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
        font.format("Courier").encode(),
        font.format("Courier-Bold").encode(),
    ]
    for i, page in enumerate(pages):
        stream = b"\n".join(page.ops)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {WIDTH} {HEIGHT}] /Contents {6 + 2 * i}"
            " 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>".encode()
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    return (
        out
        + (
            f"xref\n0 {size}\n0000000000 65535 f \n{table}"
            f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF"
        ).encode()
    )


CHAR = 6.6  # width of a Courier character at 11 points


def texts(*pages, **options):
    return [line.text for line in read(make_pdf(*pages), **options).lines]


def test_struck_out_text_is_dropped_and_underlined_text_is_not():
    start = 100 + CHAR * len("released in ")
    page = Page().text(100, 200, "released in any way a manner that")
    page.bar(start, start + CHAR * len("any way"), 197)  # through the middle of the letters
    page.text(100, 230, "at the apex").bar(100, 100 + CHAR * 11, 232)
    page.text(100, 260, "below a border").bar(50, 500, 246)
    layout = read(make_pdf(page))
    assert [line.text for line in layout.lines] == [
        "released in a manner that",
        "at the apex",
        "below a border",
    ]
    assert layout.struck == len("anyway")


def test_a_box_behind_the_text_does_not_strike_it():
    page = Page().bar(90, 300, 197, height=14).text(100, 200, "a heading on a dark box")
    assert texts(page) == ["a heading on a dark box"]


def two_columns():
    return (
        Page()
        .text(70, 200, "12.2.1.i Tout manquement")
        .text(303, 200, "12.2.1.i Failure to follow")
        .text(70, 215, "aux instructions")
        .text(303, 215, "I am the second line")
    )


def test_only_the_english_column_is_kept():
    assert texts(two_columns(), english_column=True) == [
        "12.2.1.i Failure to follow",
        "I am the second line",
    ]


def test_the_columns_are_cut_at_the_gap_and_not_at_the_centre():
    """In the Code of 2026 the English column starts left of the centre of the page (297.5)."""
    page = Page().text(70, 200, "x" * 30).text(292, 200, "injury to the FIA")
    page.text(70, 215, "x" * 30).text(292, 215, "l) is a letter")
    assert texts(page, english_column=True) == ["injury to the FIA", "l) is a letter"]


def test_headers_inside_an_article_are_dropped():
    """The article goes on over the page break. The page number shares its line with the text."""
    body = [("Drivers must", "use the track"), ("at all times", "and may not"), ("leave", "it")]
    pages = []
    for number, (first, last) in enumerate(body, start=1):
        page = Page().text(480, 45, "ANNEXE L").text(70, 100, first).text(70, 775, last)
        page.text(500, 775, str(number)).text(70, 800, f"Publié le 1{number} décembre 2024")
        pages.append(page)
    layout = read(make_pdf(*pages))
    assert [line.text for line in layout.lines] == [text for page in body for text in page]
    assert layout.headers == ["#", "annexel", "publiele#decembre#"]


def test_an_article_number_at_the_top_of_many_pages_is_not_a_header():
    pages = [
        Page().text(70, 70, f"B1.6.{n}").text(140, 70, f"Title {n * '='}") for n in range(1, 6)
    ]
    pages += [Page().text(70, 70, f"{letter})  text {letter}") for letter in "abc"]
    found = texts(*pages)
    assert [t.split()[0] for t in found] == [f"B1.6.{n}" for n in range(1, 6)] + ["a)", "b)", "c)"]


def test_a_superscript_goes_back_to_its_line():
    page = Page().text(100, 200, "fastest in 16").text(100 + CHAR * 13, 196, "th", size=6)
    page.text(100 + CHAR * 16, 200, "position").text(100, 215, "next line")
    assert texts(page) == ["fastest in 16th position", "next line"]


def test_a_line_keeps_what_tells_a_heading_from_a_reference():
    page = Page().text(70, 200, "33.3", bold=True, size=9).text(100, 200, "Drivers must")
    page.text(100, 215, "33.4 and other articles")
    heading, reference = read(make_pdf(page)).lines
    assert (heading.x0, heading.bold, heading.page) == (70, True, 1)
    assert (reference.x0, reference.bold, reference.size) == (100, False, 11)


@pytest.mark.parametrize(
    ("broken", "expected"),
    [
        ("o`icial", "official"),
        ("O=icials", "Officials"),
        ("“OWicial", "“Official"),
        ("turned o` automatically", "turned off automatically"),
        ("su`iciently", "sufficiently"),
        ("Speci\ufb01c", "Specific"),
        ("non\u2010compliance", "non-compliance"),
        ("a\u202fb", "a b"),
        ("\uf0a7 item", "• item"),
        ("n = 1", "n = 1"),
    ],
)
def test_one_spelling_per_character(broken, expected):
    assert clean(broken) == expected


def test_a_word_cut_at_its_hyphen_is_put_together():
    def line(text):
        return Line(1, 0, 0, 0, 11, False, text)

    assert join([line("a Stop-"), line("and-Go Penalty and/"), line("or"), line("DOT –")]) == (
        "a Stop-and-Go Penalty and/or\nDOT –"
    )


def test_the_boxes_of_a_table_are_those_of_its_black_rules():
    page = Page()
    for y in (100, 130, 200, 230):
        page.rule(40, 560, y, y + 0.5)
    for x in (40, 300, 559.5):
        page.rule(x, x + 0.5, 100, 130).rule(x, x + 0.5, 130, 200)
    page.rule(40, 40.5, 200, 230).rule(559.5, 560, 200, 230)
    page.text(50, 120, "Offence").text(310, 120, "Race")
    page.text(50, 145, "Causing a").text(50, 160, "collision").text(310, 145, "10s Penalty")
    page.bar(45, 290, 150, height=12)  # the background of a line is not a border
    page.text(50, 220, "Pit Stops")
    boxes = read_boxes(make_pdf(page))
    assert [[[line.text for line in cell] for cell in box.cells] for box in boxes] == [
        [["Offence"], ["Race"]],
        [["Causing a", "collision"], ["10s Penalty"]],
        [["Pit Stops"]],
    ]


def test_the_space_left_by_a_struck_out_word_goes():
    chars = [{"text": c, "x0": i * 5, "x1": i * 5 + 5, "size": 10} for i, c in enumerate("a , b .")]
    assert _text(chars) == "a, b."


def char(text, width, font="AAAAAE+Aptos"):
    return {"text": text, "fontname": font, "x0": 0, "x1": width * 10, "size": 10}


def repaired(*chars):
    _repair_fonts(list(chars), b"")
    return "".join(c["text"] for c in chars)


def test_a_letter_with_the_width_of_ff_is_ff():
    usual = [char("g", 0.484), char("g", 0.484), char("U", 0.68), char("U", 0.68)]
    assert repaired(*usual, char("a", 0.5), char("g", 0.603), char("U", 0.6)) == "ggUUaffff"
    bold = "AAAAAS+Aptos-Bold"
    assert repaired(*[char("f", 0.33, bold)] * 2, char("f", 0.67, bold)) == "ffff"
    calibri = "AAAABI+Calibri"
    after = [char("a", 0.479, calibri), char("0", 0.616, calibri), char("-", 0.557, calibri)]
    assert repaired(*after, char("0", 0.507, calibri), char("-", 0.306, calibri)) == "aftti0-"
    other = "BCDEEE+ArialMT"  # squeezed text of other fonts is not a ligature
    assert repaired(*[char("g", 0.48, other)] * 2, char("g", 0.603, other)) == "ggg"


@pytest.mark.parametrize(("style", "bold"), [(0, False), (1, True), (2, False), (3, True)])
def test_a_font_without_a_name_is_bold_if_its_file_says_so(style, bold):
    head = bytes(44) + style.to_bytes(2) + bytes(8)
    entry = b"head" + bytes(4) + (28).to_bytes(4) + len(head).to_bytes(4)
    assert _is_bold_file(b"\0\1\0\0" + (1).to_bytes(2) + bytes(6) + entry + head) == bold


# --- the fixture set ----------------------------------------------------------------------------


@cache
def windows(fixture_id, size):
    """The hash of every run of `size` words on the pages of the fixture."""
    pages = by_id(fixture_id)["pages"]
    words = join([line for line in fixture_layout(fixture_id).lines if line.page in pages]).split()
    return {
        hashlib.sha256(" ".join(words[i : i + size]).encode()).hexdigest()
        for i in range(len(words) - size + 1)
    }


# its text goes on after the list of its children, so it is not in one piece until it is parsed
IN_PIECES = {("sporting-2025-5", "34.9")}
TEXTS = [
    pytest.param(f["id"], a, id=f"{f['id']}-{a['ref']}")
    for f in FIXTURES
    for a in f["articles"]
    if "text_sha256" in a and (f["id"], a["ref"]) not in IN_PIECES
]


@pytest.mark.parametrize(("fixture_id", "article"), TEXTS)
def test_the_text_of_the_fixture_articles_comes_out_clean(fixture_id, article):
    """Word by word, and so without struck-out text, headers or French in the middle."""
    assert article["text_sha256"] in windows(fixture_id, article["words"])


def test_the_repealed_wording_of_b1_6_2a_is_gone_from_issue_09():
    old, new = (
        next(a for a in by_id(i)["articles"] if a["ref"] == "B1.6.2a")
        for i in ("section-b-2026-08", "section-b-2026-09")
    )
    assert new["text_sha256"] in windows("section-b-2026-09", new["words"])
    assert old["text_sha256"] not in windows("section-b-2026-09", old["words"])
    page = " ".join(
        line.text for line in fixture_layout("section-b-2026-09").lines if line.page == 9
    )
    assert "in any way" not in page and "likely to cause" not in page
