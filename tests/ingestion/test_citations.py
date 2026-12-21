import pytest

from src.ingestion.citations import parse_citations
from src.ingestion.parsers.decision import parse_decision
from tests.ingestion.corpus import FIXTURES, fixture_text, ids


@pytest.mark.parametrize(
    ("field", "expected"),
    [  # one row of the spec's table each
        (
            "Breach of Article B1.6.2a of the 2026 FIA Formula One Regulations.",
            [("F1_REGULATIONS", "B1.6.2a")],
        ),
        (
            "Breach of Article B1.9.6 b) iii) of Section B of the Regulations.",
            [("F1_REGULATIONS", "B1.9.6b.iii")],
        ),
        (
            "Breach of Article 34.14 a) of the FIA Formula One Sporting Regulations.",
            [("F1_SPORTING_REGULATIONS", "34.14a")],
        ),
        (
            "Breach of Article 2 d) Chapter IV Appendix L of the FIA International Sporting Code.",
            [("ISC", "Appendix L, Chapter IV, Article 2 d)")],
        ),
        ("Breach of Article 12.2.1.c of the ISC.", [("ISC", "Article 12.2.1 c)")]),
        (
            "Breach of Section 2 of the Driving Standards Guidelines.",
            [("GUIDELINES", "Section 2 of the Driving Standards Guidelines")],
        ),
    ],
)
def test_wording_to_code_and_canonical_ref(field, expected):
    assert parse_citations(field).citations == expected


def test_several_citations_and_codes_in_one_field():
    field = (
        "Breach of Articles 33.3 and 33.4 of the FIA Formula One Sporting Regulations "
        "and Article 12.2.1 c) of the International Sporting Code."
    )
    assert parse_citations(field).citations == [
        ("F1_SPORTING_REGULATIONS", "33.3"),
        ("F1_SPORTING_REGULATIONS", "33.4"),
        ("ISC", "Article 12.2.1 c)"),
    ]


def test_a_clause_without_its_code_takes_the_next_one():
    field = "Breach of Appendix L Ch IV Art 1, Appendix H 2.5.4.1.b of the FIA ISC."
    assert parse_citations(field).citations == [
        ("ISC", "Appendix L, Chapter IV, Article 1"),
        ("ISC", "Appendix H, Article 2.5.4.1 b)"),
    ]


def test_codes_outside_the_list_are_reported_not_stored():
    field = (
        "Breach of Article 3.5.9 e) of the FIA Formula One Technical Regulations and "
        "non-compliance with Race Director’s Event Notes (item 1, document 5)."
    )
    result = parse_citations(field)
    assert result.citations == []
    assert result.unsupported == [
        "Article 3.5.9 e) of the FIA Formula One Technical Regulations",
        "Race Director's Event Notes (item 1, document 5)",
    ]


def test_the_two_spellings_of_one_reference_meet():
    a = parse_citations("Breach of Article 34.14(a) of the FIA Formula One Sporting Regulations.")
    b = parse_citations("Breach of Article 34.14 a) of the FIA Formula One Sporting Regulations.")
    assert a.citations == b.citations == [("F1_SPORTING_REGULATIONS", "34.14a")]


DECISIONS = [f for f in FIXTURES if f["status"] == "published" and f["expected"]["decision"]]


@pytest.mark.parametrize("fixture", DECISIONS, ids=ids(DECISIONS))
def test_citations_of_every_fixture_decision(fixture):
    expected = fixture["expected"]["decision"]
    result = parse_citations(parse_decision(fixture_text(fixture["id"]).norm).get("infringement"))
    assert result.citations == [(c["code"], c["ref"]) for c in expected["citations"]]
    assert result.unsupported == expected.get("unsupported_citations", [])


def test_sections_of_the_f1_regulations_other_than_b_are_reported():
    result = parse_citations("Breach of Article C9.3 of the FIA F1 Regulations.")
    assert result.citations == []
    assert result.unsupported == ["Article C9.3 of the FIA F1 Regulations"]


def test_sporting_regulation_in_the_singular():
    cited = parse_citations("Breach of Article 34.7 of the FIA Formula One Sporting Regulation")
    assert cited.citations == [("F1_SPORTING_REGULATIONS", "34.7")] and not cited.unsupported


def test_a_breach_without_the_word_article():
    cited = parse_citations("Breach of 40.9 of the FIA Formula One Sporting Regulations.")
    assert cited.citations == [("F1_SPORTING_REGULATIONS", "40.9")] and not cited.unsupported


def test_a_misspelt_sporting_regulations():  # Great Britain 2025 doc 25
    cited = parse_citations(
        "Breach of Article 37.6 (a) of the FIA Formula One Sporting Regualtions."
    )
    assert cited.citations == [("F1_SPORTING_REGULATIONS", "37.6a")] and not cited.unsupported
