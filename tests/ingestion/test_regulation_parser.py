"""The parser of the F1 regulations, on lines written here and on the fixture set."""

import hashlib
from functools import cache

import pytest

from src.common import refs
from src.ingestion.layout import Layout, Line
from src.ingestion.parsers.regulation import parse
from tests.ingestion.regulations_corpus import FIXTURES, fixture_layout

OLD, NEW = refs.F1_SPORTING_REGULATIONS, refs.F1_REGULATIONS
F1_FIXTURES = [f for f in FIXTURES if f["code"] in (OLD, NEW)]


def page(*rows, number=1):
    """Lines from `(x0, text)`; a text in `**` is all bold, `*34.1* text` has a bold number.
    A row that is only a number is a vertical gap."""
    lines, top = [], 80.0
    for row in rows:
        if isinstance(row, int):
            top += row
            continue
        x0, text = row
        all_bold, bold = text.startswith("**"), text.startswith("*")
        lines.append(Line(number, top, x0, 500, 11, bold, text.replace("*", ""), all_bold))
        top += 15
    return lines


def tree(code, *pages):
    parsed = parse(Layout([line for lines in pages for line in lines], 0, []), code)
    return {a.ref: a for a in parsed.articles}, parsed.notes


def test_the_format_until_2025():
    articles, notes = tree(
        OLD,
        page(
            (71, "**1) REGULATIONS**"),
            (71, "*1.1* The final text"),
            (99, "goes on here:"),
            (99, "a) A letter"),
            (128, "with two lines."),
            (128, "i) A numeral"),
            (99, "At all times drivers obey."),
            (71, "*1.2* Another."),
        ),
    )
    assert {ref: (a.parent_ref, a.title) for ref, a in articles.items()} == {
        "1": (None, "REGULATIONS"),
        "1.1": ("1", None),
        "1.1a": ("1.1", None),
        "1.1a.i": ("1.1a", None),
        "1.2": ("1", None),
    }
    assert articles["1"].text == "REGULATIONS"
    assert articles["1.1"].text == "The final text\ngoes on here:\nAt all times drivers obey."
    assert articles["1.1a"].text == "A letter\nwith two lines."
    assert notes == []


def test_the_format_of_2026():
    articles, _ = tree(
        NEW,
        page(
            (43, "**ARTICLE B1: ORGANISATION OF A**"),
            (43, "**COMPETITION**"),
            (49, "Advisory Committee: SAC"),
            (43, "**B1.1 Pit Lane**"),
            10,
            (43, "*B1.1.1* Pit Lane Safety"),
            10,
            (92, "In all cases:"),
            (92, "a. One"),
            (113, "i. Two"),
            (43, "*B1.1.2* Any driver"),
            (92, "must stop."),
            (43, "*B1.1.3* Refuelling is forbidden."),
        ),
    )
    assert articles["B1"].title == "ORGANISATION OF A COMPETITION"
    assert (articles["B1.1"].title, articles["B1.1"].text) == ("Pit Lane", "Pit Lane")
    assert (articles["B1.1.1"].title, articles["B1.1.1"].text) == (
        "Pit Lane Safety",
        "In all cases:",
    )
    assert articles["B1.1.1a.i"].parent_ref == "B1.1.1a"
    assert (articles["B1.1.2"].title, articles["B1.1.2"].text) == (None, "Any driver\nmust stop.")
    assert articles["B1.1.3"].title is None


@pytest.mark.parametrize(
    "row",
    [
        (99, "1.3 and Article 1.4 apply."),  # indented
        (71, "1.3 and Article 1.4 apply."),  # at the margin, but not bold
        (71, "*1.1* and Article 1.4 apply."),  # bold at the margin, but lower
    ],
)
def test_a_cross_reference_at_the_start_of_a_line_is_not_a_heading(row):
    articles, _ = tree(
        OLD, page((71, "**1) A**"), (71, "*1.1* x"), (71, "*1.2* As said in Article"), row)
    )
    assert list(articles) == ["1", "1.1", "1.2"]
    assert articles["1.2"].text.endswith("and Article 1.4 apply.")


def test_the_contents_and_the_appendices_give_no_article():
    contents = page(
        (43, "**ARTICLE B1: FORMAT 4**"),
        (57, "B1.1 General 4"),
        (43, "**APPENDIX B1: DEFINITIONS 84**"),
    )
    body = page((43, "**ARTICLE B1: FORMAT**"), (43, "**B1.1 General**"), number=4)
    end = page(
        (43, "**APPENDIX B1: DEFINITIONS**"),
        (43, "**ARTICLE B2: A CHANGE FOR 2027**"),
        number=84,
    )
    articles, _ = tree(NEW, contents, body, end)
    assert [(a.ref, a.page) for a in articles.values()] == [("B1", 4), ("B1.1", 4)]


def test_a_table_stays_in_the_text_of_its_article():
    articles, _ = tree(
        OLD,
        page(
            (71, "**6) POINTS**"),
            (71, "*6.1* The scale is:"),
            (207, "**Position Points**"),
            (223, "1st 25"),
            (222, "2nd 18"),
            (99, "One more point is awarded."),
        ),
    )
    assert articles["6.1"].text == (
        "The scale is:\nPosition Points\n1st 25\n2nd 18\nOne more point is awarded."
    )


def test_a_letter_on_the_line_of_the_number():
    articles, _ = tree(
        OLD, page((71, "**1) A**"), (71, "*1.1* a) First"), (128, "goes on"), (99, "b) Second"))
    )
    assert articles["1.1"].text == ""
    assert articles["1.1a"].text == "First\ngoes on"
    assert articles["1.1b"].text == "Second"


def test_a_second_list_with_the_same_letters_stays_as_text():
    articles, notes = tree(
        OLD,
        page(
            (71, "**1) A**"),
            (71, "*1.1* Factors:"),
            (99, "a) one"),
            (99, "Mitigating:"),
            (99, "a) two"),
            (99, "b) three"),
        ),
    )
    assert list(articles) == ["1", "1.1", "1.1a"]
    assert articles["1.1"].text == "Factors:\nMitigating:\na) two\nb) three"
    assert len(notes) == 2


def test_the_letter_i_and_the_numeral_i():
    letters = [(99, f"{letter}) text") for letter in "abcdefghi"]
    articles, _ = tree(OLD, page((71, "**1) A**"), (71, "*1.1* x"), *letters, (128, "i) deep")))
    assert articles["1.1i"].parent_ref == "1.1"
    assert articles["1.1i.i"].text == "deep"


def test_a_skipped_number_is_noted():
    _, notes = tree(OLD, page((71, "**1) A**"), (71, "*1.1* x"), (71, "*1.3* y")))
    assert notes == ["p1: gap between 1.1 and 1.3"]


def test_a_document_without_headings_is_an_error():
    with pytest.raises(ValueError):
        tree(OLD, page((71, "Nothing here")))


# --- the fixture set ----------------------------------------------------------------------------


@cache
def fixture_articles(fixture_id, code):
    parsed = parse(fixture_layout(fixture_id), code)
    return {a.ref: a for a in parsed.articles}, parsed.notes


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [pytest.param(f, a, id=f"{f['id']}-{a['ref']}") for f in F1_FIXTURES for a in f["articles"]],
)
def test_the_fixture_articles(fixture, expected):
    article = fixture_articles(fixture["id"], fixture["code"])[0][expected["ref"]]
    assert (article.parent_ref, article.title) == (expected["parent_ref"], expected["title"])
    if "text_sha256" in expected:
        text = " ".join(article.text.split())
        assert hashlib.sha256(text.encode()).hexdigest() == expected["text_sha256"]


@pytest.mark.parametrize("fixture", F1_FIXTURES, ids=lambda f: f["id"])
def test_every_reference_is_canonical_and_has_its_parent(fixture):
    articles, notes = fixture_articles(fixture["id"], fixture["code"])
    assert len(articles) > 400
    for article in articles.values():
        assert refs.canonical(fixture["code"], article.ref) == article.ref
        assert article.parent_ref is None or article.parent_ref in articles
    assert [n for n in notes if "gap" in n and not _ERRATA.get((fixture["id"], n))] == []


# numbering mistakes of the FIA, read on the page
_ERRATA = dict.fromkeys(
    [
        ("sporting-2025-5", "p35: gap between v and vii in 30.5h"),
        ("section-b-2026-08", "p4: gap between c and f in B1.2.1"),  # d and e in a second column
        ("section-b-2026-09", "p4: gap between c and f in B1.2.1"),
        ("section-a-2026-03", "p16: gap between c and e in A3.6.5"),
        ("section-a-2026-03", "p26: gap between iv and vi in A6.1.2b"),
        ("section-a-2026-03", "p41: gap between a and c in A9.3.2"),
    ],
    True,
)


def test_a_repaired_ligature_does_not_open_a_version():
    old, new = (
        fixture_articles(f"section-b-2026-{issue}", NEW)[0]["B1.3"].text for issue in ("08", "09")
    )
    assert old == new == "Officials"
