from datetime import date

import pytest

from src.common import refs
from src.index.headers import ArticleVersion, ArticleVersions, article_header, cut_at_word

JANUARY, FEBRUARY, JUNE = date(2026, 1, 1), date(2026, 2, 27), date(2026, 6, 25)
BEFORE_FEBRUARY = date(2026, 2, 26)


def _article(ref, parent=None, title=None, text="", start=JANUARY, end=None, **other):
    values = {"article_id": 1, "code": refs.F1_REGULATIONS, "section": "B"} | other
    return ArticleVersion(
        ref=ref,
        parent_ref=parent,
        title=title,
        text=text or title or "",
        in_force_from=start,
        in_force_to=end,
        **values,
    )


def _header(article, *others, limit=200):
    return article_header(article, ArticleVersions([article, *others]), limit)


TOP = _article("B1", title="ORGANISATION OF A COMPETITION")
INCIDENT = (
    "In the event of an incident during any TTCS, the stewards may impose any one of the penalties"
    "\nbelow on any driver involved in an Incident:"
)
PENALTY = _article("B1.9.5i", "B1.9.5", text="Disqualification from the results.", start=FEBRUARY)


def test_the_header_of_the_spec():
    others = [
        TOP,
        _article("B1.9", "B1", title="Driving", end=BEFORE_FEBRUARY),
        _article("B1.9", "B1", title="Incidents, Infringements & Penalties", start=FEBRUARY),
        _article("B1.9.5", "B1.9", text="At no time may a Car be slow.", end=BEFORE_FEBRUARY),
        _article(
            "B1.9.5",
            "B1.9",
            title="Penalties for Incident(s) during a TTCS",
            text=INCIDENT,
            start=FEBRUARY,
        ),
    ]
    assert _header(PENALTY, *others) == (
        "F1 Regulations, Section B, in force from 2026-02-27\n"
        "B1.9.5i\n"
        "ORGANISATION OF A COMPETITION > Incidents, Infringements & Penalties > "
        "Penalties for Incident(s) during a TTCS\n"
        "In the event of an incident during any TTCS, the stewards may impose any one of the "
        "penalties below on any driver involved in an Incident:"
    )


def test_a_later_change_of_the_parent_changes_nothing():
    child = _article("B1.6.2a", "B1.6.2", text="Unsafe release.")
    before = _header(child, _article("B1.6.2", title="Old title", text="Old text."))
    after = _header(
        child,
        _article("B1.6.2", title="New title", text="New text.", start=JUNE),
        _article("B1.6.2", title="Old title", text="Old text.", end=date(2026, 6, 24)),
    )
    assert "Old title\nOld text." in before
    assert after == before


def test_a_parent_that_is_only_a_title_adds_no_text():
    child = _article("B1.9", "B1", title="Driving")
    assert _header(child, TOP) == (
        "F1 Regulations, Section B, in force from 2026-01-01\n"
        "B1.9\n"
        "ORGANISATION OF A COMPETITION > Driving"
    )


def test_an_article_without_parent_or_title():
    assert _header(_article("B1", text="Some text.")) == (
        "F1 Regulations, Section B, in force from 2026-01-01\nB1"
    )


def test_a_parent_that_does_not_exist_is_left_out():
    assert _header(PENALTY) == "F1 Regulations, Section B, in force from 2026-02-27\nB1.9.5i"


def test_the_parent_is_the_one_of_the_same_code():
    other = _article("B1.9.5", title="Other", code=refs.F1_SPORTING_REGULATIONS)
    assert "Other" not in _header(PENALTY, other)


def test_the_header_has_no_end_date():
    article = _article("B1", title="Title", end=date(2026, 12, 31))
    assert "2026-12-31" not in _header(article)


@pytest.mark.parametrize(
    ("code", "section", "ref", "first_line"),
    [
        (refs.F1_REGULATIONS, "A", "A5.4", "F1 Regulations, Section A"),
        (refs.F1_SPORTING_REGULATIONS, None, "34.14a", "F1 Sporting Regulations"),
        (
            refs.ISC,
            "Appendix L",
            "Appendix L, Chapter IV, Article 2",
            "International Sporting Code",
        ),
        (refs.GUIDELINES, "Penalties", "Penalties, 1", "FIA Stewards' Guidelines"),
    ],
)
def test_the_first_lines_of_each_code(code, section, ref, first_line):
    header = _header(_article(ref, text="Text.", code=code, section=section))
    assert header == f"{first_line}, in force from 2026-01-01\n{ref}"


def test_the_parent_text_is_cut_at_a_word():
    parent = _article("B1.9.5", text="The stewards may impose\nany one of the penalties")
    assert _header(PENALTY, parent, limit=26).endswith("\nThe stewards may impose")
    assert _header(PENALTY, parent, limit=27).endswith("\nThe stewards may impose any")


@pytest.mark.parametrize(
    ("limit", "expected"), [(3, "one"), (6, "one"), (7, "one two"), (20, "one two"), (2, "on")]
)
def test_cut_at_word(limit, expected):
    assert cut_at_word("one two", limit) == expected
