"""The parser of the stewards' guidelines, on lines written here and on the four fixtures."""

import hashlib
from functools import cache

import pytest

from src.common import refs
from src.ingestion.layout import Box, Layout, Line, read_boxes
from src.ingestion.parsers.guidelines import (
    PENALTIES,
    parse_driving_standards,
    parse_penalties,
)
from tests.ingestion.regulations_corpus import FIXTURES, by_id, fixture_bytes, fixture_layout

GUIDELINES = [f for f in FIXTURES if f["code"] == refs.GUIDELINES]


def line(text, top=100.0, page=1):
    return Line(
        page, top, 50, 500, 11, text.startswith("**"), text.replace("**", ""), text[:2] == "**"
    )


def test_the_lettered_sections():
    texts = ["1. A caveat", "**A. Overtaking on the INSIDE:**", "To be entitled:", "i) Have its"]
    texts += [
        "**APEX**",
        "**B. Chicanes**",
        "B. is not bold",
        "**APPENDIX 1: CONTEXT**",
        "**C. X**",
    ]
    parsed = parse_driving_standards(Layout([line(text) for text in texts], 0, []))
    assert [(a.ref, a.title, a.text) for a in parsed.articles] == [
        (
            "Driving Standards, A",
            "Overtaking on the INSIDE",
            "To be entitled:\ni) Have its\nAPEX",
        ),
        ("Driving Standards, B", "Chicanes", "B. is not bold"),
    ]


def test_a_document_without_sections_or_offences_is_an_error():
    with pytest.raises(ValueError):
        parse_driving_standards(Layout([line("Nothing")], 0, []))
    with pytest.raises(ValueError):
        parse_penalties([])


def row(*cells, page=1):
    """A box; a cell is a list of `(top, text)` or a text at the top."""
    cells = [[(100, cell)] if isinstance(cell, str) else cell for cell in cells]
    return Box(page, [[line(text, top) for top, text in cell if text] for cell in cells])


HEADER = row("Offence", "SR Article", "Qualifying", "PP", "Race", "PP")


def penalties(*rows):
    return {a.ref: a for a in parse_penalties([HEADER, *rows]).articles}


def test_an_offence_with_its_variants_and_the_points_of_each_penalty():
    articles = penalties(
        row(
            [
                (100, "Causing a collision"),
                (112, "Clarification: any contact"),
                (150, "- Causing a collision with"),
                (162, "reckless intent"),
            ],
            [(100, "App. L, Ch. IV,"), (112, "2(d)")],
            [(100, "Reprimand or"), (114, "Grid Place penalty"), (150, "As above")],
            [(100, "0"), (114, "3*"), (150, "4")],
            [(101, "10s Penalty, Drive-"), (113, "Through")],
            [(101, "3*")],
        )
    )
    assert list(articles) == ["Penalties, Causing a collision"]
    article = articles["Penalties, Causing a collision"]
    assert (article.parent_ref, article.title) == (None, "Causing a collision")
    assert article.text.splitlines() == [
        "Causing a collision Clarification: any contact",
        "SR Article: App. L, Ch. IV, 2(d)",
        "Qualifying: Reprimand or [points: 0] Grid Place penalty [points: 3*]",
        "Race: 10s Penalty, Drive-Through [points: 3*]",
        "- Causing a collision with reckless intent",
        "Qualifying: As above [points: 4]",
    ]


@pytest.mark.parametrize(
    ("cell", "name"),
    [
        ("Overtaking the SC (See list of exceptions in Section B)", "Overtaking the SC"),
        ("Failure to re-establish position (“Standing Start”)", None),
        ("** Any Misconduct. To be understood in particular, coarse.", "Any Misconduct"),
        ("Abuse of officials. See Table Below [Note 4].", "Abuse of officials"),
        (
            "Change of PU Elements in excess of allowance:",
            "Change of PU Elements in excess of allowance",
        ),
    ],
)
def test_the_name_of_an_offence(cell, name):
    assert list(penalties(row(cell, "", "", "", "", ""))) == [f"Penalties, {name or cell}"]


def test_offences_that_share_a_box_share_the_article():
    cell = [(100, "Speeding in the pit lane by 5"), (115, "Speeding in the pit lane by 9")]
    articles = penalties(row(cell, "34.7(c)", "", "", [(100, "5s"), (115, "Drive-Through")], ""))
    (article,) = articles.values()
    assert article.title == "Speeding in the pit lane by 5 / Speeding in the pit lane by 9"
    assert article.text.splitlines()[-2:] == [
        "Speeding in the pit lane by 9",
        "Race: Drive-Through",
    ]


def test_two_offences_with_the_same_name_take_the_heading_of_their_group():
    offence = row("Wheels not fitted", "43.5", "", "", "10s", "0")
    other = row("Jump start", "48.1", "", "", "5s", "0")
    articles = penalties(row("Start Procedure"), offence, other, row("Resuming a Race"), offence)
    assert list(articles) == [
        "Penalties, Wheels not fitted (Start Procedure)",
        "Penalties, Jump start",
        "Penalties, Wheels not fitted (Resuming a Race)",
    ]
    assert articles["Penalties, Wheels not fitted (Start Procedure)"].title == "Wheels not fitted"
    with pytest.raises(ValueError, match="same name"):
        penalties(row("Start Procedure"), offence, offence)


def test_a_row_that_does_not_fit_its_header_is_an_error():
    with pytest.raises(ValueError, match="p1"):
        penalties(row("Jump start", "48.1", "5s"))


# --- the fixture set ----------------------------------------------------------------------------


@cache
def fixture_articles(fixture_id):
    if by_id(fixture_id)["section"] == PENALTIES:
        parsed = parse_penalties(read_boxes(fixture_bytes(fixture_id)))
    else:
        parsed = parse_driving_standards(fixture_layout(fixture_id))
    return {a.ref: a for a in parsed.articles}


@pytest.mark.parametrize(
    ("fixture_id", "expected"),
    [
        pytest.param(f["id"], a, id=f"{f['id']}-{a['ref']}")
        for f in GUIDELINES
        for a in f["articles"]
    ],
)
def test_the_fixture_articles(fixture_id, expected):
    article = fixture_articles(fixture_id)[expected["ref"]]
    assert (article.parent_ref, article.title) == (expected["parent_ref"], expected["title"])
    if "text_sha256" in expected:
        text = " ".join(article.text.split())
        assert hashlib.sha256(text.encode()).hexdigest() == expected["text_sha256"]


@pytest.mark.parametrize("fixture", GUIDELINES, ids=lambda f: f["id"])
def test_every_reference_is_canonical_and_complete(fixture):
    articles = fixture_articles(fixture["id"])
    if "all_refs" in fixture:  # A to J in 2025, A to L in 2026
        assert list(articles) == fixture["all_refs"]
    for ref in articles:
        assert refs.canonical(refs.GUIDELINES, ref) == ref


@pytest.mark.parametrize(
    ("fixture_id", "offences", "race", "free_practice"),
    [
        (
            "penalties-2025",
            94,
            "Race",
            "Free Practice: Reprimand or [points: 0] Grid Place penalty [points: 3*]",
        ),
        (
            "penalties-2026",
            93,
            "TTCS",
            "Free Practice: Reprimand or Grid Place penalty [points: 0 to 3*]",
        ),
    ],
)
def test_the_penalty_tables(fixture_id, offences, race, free_practice):
    """The numbers were counted on the boxes of the pages; the rows were read on them."""
    articles = fixture_articles(fixture_id)
    assert len(articles) == offences
    collision = articles["Penalties, Causing a collision"].text.splitlines()
    assert free_practice in collision
    reckless = collision.index("- Causing a collision with apparent deliberate or reckless intent")
    assert collision[reckless + 1].endswith("Drop of 10 or more grid positions [points: 4]")
    speeding = next(a for ref, a in articles.items() if "less than 6km/h" in ref)
    assert f"{race}: Drive-Through [points: 0]" in speeding.text
