"""The parser of the Code and its Appendices L and H, on lines written here and on the fixtures."""

import hashlib
import re
from functools import cache

import pytest

from src.common import refs
from src.ingestion.layout import Layout, Line
from src.ingestion.parsers.isc import APPENDIX_H, APPENDIX_L, CODE, parse
from tests.ingestion.regulations_corpus import FIXTURES, fixture_layout

ISC_FIXTURES = [f for f in FIXTURES if f["code"] == refs.ISC]


def lines(*rows, number=1, size=10):
    """Lines from `(x0, text)`; a text in `**` is all bold, `*12.1.1* text` has a bold number.
    A row that is only a number is a vertical gap."""
    result, top = [], 80.0
    for row in rows:
        if isinstance(row, int):
            top += row
            continue
        x0, text = row
        bold, all_bold = text.startswith("*"), text.startswith("**")
        result.append(Line(number, top, x0, 550, size, bold, text.replace("*", ""), all_bold))
        top += 12
    return result


def tree(section, *groups):
    parsed = parse(Layout([line for group in groups for line in group], 0, []), section)
    return {a.ref: a for a in parsed.articles}, parsed.notes


def test_the_code():
    articles, notes = tree(
        CODE,
        lines(
            (300, "**ARTICLE 1 OFFENCES AND**"),
            (300, "**PENALTIES**"),
            (300, "**ARTICLE 1.1 BREACH OF RULES**"),
            (300, "*1.1.1* Limitation period"),
            12,
            (300, "*1.1.1.a* Five years, under"),
            (300, "1.1.1.b below."),
            12,
            (300, "*1.1.1.b* It runs:"),
            (300, "*1.1.1.b.i* from the date"),
            (300, "*1.1.2* Any offence"),
            (320, "• a bullet"),
        ),
    )
    assert {ref: (a.parent_ref, a.title) for ref, a in articles.items()} == {
        "Article 1": (None, "OFFENCES AND PENALTIES"),
        "Article 1.1": ("Article 1", "BREACH OF RULES"),
        "Article 1.1.1": ("Article 1.1", "Limitation period"),
        "Article 1.1.1 a)": ("Article 1.1.1", None),
        "Article 1.1.1 b)": ("Article 1.1.1", None),
        "Article 1.1.1 b) i)": ("Article 1.1.1 b)", None),
        "Article 1.1.2": ("Article 1.1", None),
    }
    assert articles["Article 1.1.1 a)"].text == "Five years, under\n1.1.1.b below."
    assert articles["Article 1.1.2"].text == "Any offence\n• a bullet"
    assert notes == []


def test_a_number_the_code_does_not_print_gives_no_article():
    articles, notes = tree(
        CODE, lines((300, "**ARTICLE 1 REVIEW**"), (300, "*1.1.1* If"), (300, "*1.1.2* This"))
    )
    assert "Article 1.1" not in articles
    assert articles["Article 1.1.1"].parent_ref == "Article 1"
    assert notes == ["p1: gap between 1 and 1.1.1"]


def test_a_number_written_with_spaces():
    articles, _ = tree(
        CODE, lines((300, "**ARTICLE 1 A**"), (300, "*1 . 1* Subject"), (300, "*1.2* Any"))
    )
    assert articles["Article 1.1"].text == "Subject"


def test_a_number_repeated_under_its_title():
    articles, notes = tree(
        CODE, lines((300, "**ARTICLE 1 RIGHT**"), 12, (300, "*1* It lies with a Competitor."))
    )
    assert articles["Article 1"].title == "RIGHT"
    assert articles["Article 1"].text == "It lies with a Competitor."
    assert notes == []


def appendix_l():
    return [
        lines((303, "**CHAPTER II - MEDICAL**"), (303, "**1. A visit**")),
        lines((303, "**CHAPTER III - EQUIPMENT**"), (303, "**1. Helmets**"), (303, "Wear them.")),
        lines((374, "8860-2018"), (300, "opilotes de Priorité 1 ou"), size=6.5),
        lines(
            (308, "**CHAPTER IV - CODE OF DRIVING CONDUCT**"),
            (390, "**ON CIRCUITS**"),
            (303, "**1. Observance of signals**"),
            (303, "**2. Overtaking, car control and**"),
            (303, "**track limits**"),
            (303, "a) A car alone"),
            (303, "may use the track."),
            12,
            (303, "If it is caught,"),
            (303, "a) above applies."),
            (303, "b) Overtaking is free."),
            number=2,
        ),
        lines((309, "**CHAPTER V - OFFROAD**"), (303, "**1. Observance of signals**"), number=3),
        lines((346, "**MODIFICATIONS FOR 2027**"), number=4),
        lines((308, "**CHAPTER IV - CODE**"), (303, "**3. New rule**"), number=5),
    ]


def test_only_chapters_iii_and_iv_of_appendix_l():
    articles, _ = tree(APPENDIX_L, *appendix_l())
    assert list(articles) == [
        "Appendix L, Chapter III, Article 1",
        "Appendix L, Chapter IV, Article 1",
        "Appendix L, Chapter IV, Article 2",
        "Appendix L, Chapter IV, Article 2 a)",
        "Appendix L, Chapter IV, Article 2 b)",
    ]
    article = articles["Appendix L, Chapter IV, Article 2"]
    assert article.title == article.text == "Overtaking, car control and track limits"
    assert article.parent_ref is None


def test_the_text_of_a_letter_that_is_not_indented_stays_in_it():
    articles, _ = tree(APPENDIX_L, *appendix_l())
    assert articles["Appendix L, Chapter IV, Article 2 a)"].text == (
        "A car alone\nmay use the track.\nIf it is caught,\na) above applies."
    )


def test_a_table_cut_by_the_column_is_left_out_with_a_note():
    articles, notes = tree(APPENDIX_L, *appendix_l())
    assert articles["Appendix L, Chapter III, Article 1"].text == "Wear them."
    assert "p1: table left out" in notes


def test_only_article_2_of_appendix_h():
    articles, _ = tree(
        APPENDIX_H,
        lines((303, "**ARTICLE 2 - CIRCUIT RACING**"), size=6.5),  # the contents
        lines((340, "**ARTICLE 1 – OBJECT**"), (303, "**1.1 AIM**")),
        lines(
            (340, "**ARTICLE 2 – CIRCUIT RACING**"),
            (303, "**2.1 RACE CONTROL**"),
            (326, "It has:"),
            (328, "a) a telephone"),
            (340, "with two lines;"),
            (328, "b) a radio."),
            (326, "It must be quiet."),
            (303, "**2.2. SIGNALS**"),
            (328, "**a) Red flag**"),
            (326, "Shown waved."),
        ),
        lines((340, "**ARTICLE 3 – AUTOCROSS**"), (303, "**3.1 GENERAL**")),
        lines((321, "**MODIFICATIONS FOR 2027**"), (340, "**ARTICLE 2 – CIRCUIT RACING**")),
        lines((303, "**2.1 RACE CONTROL**"), (326, "A new text.")),
    )
    assert list(articles) == [
        f"Appendix H, Article {ref}" for ref in ("2", "2.1", "2.1 a)", "2.1 b)", "2.2", "2.2 a)")
    ]
    assert articles["Appendix H, Article 2"].title == "CIRCUIT RACING"
    # a hanging list: the line that is not indented is of the article
    assert articles["Appendix H, Article 2.1"].text == "It has:\nIt must be quiet."
    assert articles["Appendix H, Article 2.1 b)"].text == "a radio."
    assert articles["Appendix H, Article 2.2 a)"].title == "Red flag"
    assert articles["Appendix H, Article 2.2 a)"].text == "Shown waved."


def test_a_document_without_headings_and_an_unknown_section_are_errors():
    with pytest.raises(ValueError):
        tree(CODE, lines((300, "Nothing here")))
    with pytest.raises(ValueError):
        tree("Appendix B", lines((300, "**1. Conduct**")))


# --- the fixture set ----------------------------------------------------------------------------


@cache
def fixture_articles(fixture_id):
    section = next(f for f in ISC_FIXTURES if f["id"] == fixture_id).get("section") or CODE
    parsed = parse(fixture_layout(fixture_id), section)
    return {a.ref: a for a in parsed.articles}


@pytest.mark.parametrize(
    ("fixture_id", "expected"),
    [
        pytest.param(f["id"], a, id=f"{f['id']}-{a['ref']}")
        for f in ISC_FIXTURES
        for a in f["articles"]
    ],
)
def test_the_fixture_articles(fixture_id, expected):
    article = fixture_articles(fixture_id)[expected["ref"]]
    assert (article.parent_ref, article.title) == (expected["parent_ref"], expected["title"])
    if "text_sha256" in expected:
        text = " ".join(article.text.split())
        assert hashlib.sha256(text.encode()).hexdigest() == expected["text_sha256"]


_HEADER = re.compile(r"ANNEXE [LH]|APPENDIX [LH] 20|Publié le|Published on|Application au")
_FRENCH = re.compile(r"\b(?:le|les|des|une|est|sont|pour|dans|doit|être|avec|qui|aux|du)\b")


@pytest.mark.parametrize("fixture_id", [f["id"] for f in ISC_FIXTURES])
def test_every_article_is_canonical_english_and_has_its_parent(fixture_id):
    articles = fixture_articles(fixture_id)
    for article in articles.values():
        assert refs.canonical(refs.ISC, article.ref) == article.ref
        assert article.parent_ref is None or article.parent_ref in articles
        assert not _HEADER.search(article.text)
        assert len(_FRENCH.findall(article.text)) < 2


def test_the_changes_for_2027_are_not_the_text_in_force():
    pages = {a.page for a in fixture_articles("appendix-h-2026").values()}
    assert max(pages) < 60  # Article 3 starts there; the changes for 2027 are on page 176


def test_the_title_of_a_chapter_is_not_in_the_chapter_before():
    for fixture_id in ("appendix-l-2022", "appendix-l-2024"):
        article = fixture_articles(fixture_id)["Appendix L, Chapter III, Article 5"]
        assert "ON CIRCUITS" not in article.text


def test_a_heading_with_a_space_inside_its_first_word():
    articles, notes = tree(
        CODE, lines((300, "**ARTICLE 1 APPEALS**"), (300, "**A RTICLE 1.1 JURISDICTION**"))
    )
    assert articles["Article 1.1"].title == "JURISDICTION" and not notes
    assert articles["Article 1"].text == "APPEALS"
