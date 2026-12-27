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


SPORTING = "F1_SPORTING_REGULATIONS"
MISCONDUCT = ("ISC", "Article 12.2.1 i)")
YELLOW_FLAG = ("ISC", "Appendix H, Article 2.5.5 b)")


@pytest.mark.parametrize(
    ("field", "expected"),
    [  # spec 03: every wording that gave an article of the Sporting Regulations the code ISC
        (  # Austria 2022
            "Breach of Article 33.3 of the FIA Formula One Sporting Regulations and the Race "
            "Directors’ Event Notes - Article 12.2.1 i) of the International Sporting Code.",
            [(SPORTING, "33.3"), MISCONDUCT],
        ),
        (  # Spain 2022
            "Breach of Article 33.3 of the Formula One Sporting Regulations and the Race Directors "
            "Event Notes (Article 12.2.1.i) of the International Sporting Code).",
            [(SPORTING, "33.3"), MISCONDUCT],
        ),
        (  # United States 2022
            "Breach of Article 33.3 of the FIA Formula One Sporting Regulations and the Race "
            "Directors’ Instructions - Article 12.2.1 i) of the International Sporting Code.",
            [(SPORTING, "33.3"), MISCONDUCT],
        ),
        (  # Austria 2022, car 63
            "Breach of Article 12.2.1.h) of the FIA International Sporting Code and/or Article "
            "26.7 b) of the FIA Formula One Sporting Regulations.",
            [("ISC", "Article 12.2.1 h)"), (SPORTING, "26.7b")],
        ),
        (  # Azerbaijan 2024
            "Breach of Article 12.2.1 h) of the International Sporting Code and/or Article 56.6 "
            "of the FIA Formula One Sporting Regulations.",
            [("ISC", "Article 12.2.1 h)"), (SPORTING, "56.6")],
        ),
        (  # Bahrain 2023
            "Breach of Article 33.3 of the FIA Formula One Sporting Regulations, Article 12.2.1 i) "
            "of the International Sporting Code and non-compliance with Race Director’s Event",
            [(SPORTING, "33.3"), MISCONDUCT],
        ),
        (  # Qatar 2025
            "Breach of Article 33.4 of the FIA Formula One Sporting Regulations, Breach of Article "
            "12.2.1 i) of the International Sporting Code and non-compliance with Race Director’s "
            "Event Notes (item 1, document 5).",
            [(SPORTING, "33.4"), MISCONDUCT],
        ),
        (  # Belgium 2025: the second code comes before its article
            "Breach of Article 34.8 of the FIA Formula One Sporting Regulations. Alleged breach of "
            "the FIA International Sporting Code Appendix L Chapter IV Article 2d) – Causing a "
            "Collision",
            [(SPORTING, "34.8"), ("ISC", "Appendix L, Chapter IV, Article 2 d)")],
        ),
        (  # Las Vegas 2025
            "Alleged breach of Appendix H, Article 2.5.5 b) of the International Sporting Code, "
            "Article 26.1b of the FIA Formula One Sporting Regulations.",
            [YELLOW_FLAG, (SPORTING, "26.1b")],
        ),
        (  # São Paulo 2025: no "of the" before the code
            "Breach of Appendix H, Article 2.5.5 b) of the International Sporting Code, Article "
            "26.1b 2025 FIA Formula One Sporting Regulations",
            [YELLOW_FLAG, (SPORTING, "26.1b")],
        ),
        (  # Singapore 2025, car 63: a full stop between the two
            "Alleged breach of Appendix H, Article 2.5.5 b) of the International Sporting Code. "
            "Article 26.1a 2025 FIA Formula One Sporting Regulations.",
            [YELLOW_FLAG, (SPORTING, "26.1a")],
        ),
    ],
)
def test_each_article_takes_the_code_named_next_to_it(field, expected):
    assert parse_citations(field).citations == expected


def test_an_article_of_the_event_notes_is_not_one_of_the_isc():  # Abu Dhabi 2025, car 10
    result = parse_citations(
        "Breach of Article 33.3 of the FIA Formula One Sporting Regulations, Breach of Appendix L, "
        "Chapter IV, Article 2 c) of the International Sporting Code. and the Race Directors’ "
        "Event Notes Art 18.1 - Article 12.2.1 i) of the International Sporting Code."
    )
    assert result.citations == [
        (SPORTING, "33.3"),
        ("ISC", "Appendix L, Chapter IV, Article 2 c)"),
        MISCONDUCT,
    ]
    assert result.unsupported == ["Event Notes Art 18.1"]


def test_an_article_next_to_the_event_notes_keeps_its_code():  # Azerbaijan 2026, car 11
    result = parse_citations(
        "Breach of Article B4.1.1 of the FIA F1 Regulations and of item 27 of the Race Director’s "
        "Competition Notes (V2)."
    )
    assert result.citations == [("F1_REGULATIONS", "B4.1.1")]


@pytest.mark.parametrize(
    "field",
    [
        "Breach of Article A2.1.3 of the FIA F1 Regulations.",
        "Breach of Article A2.1.3 of Section A of the Regulations.",
    ],
)
def test_section_a_is_a_citation(field):
    result = parse_citations(field)
    assert result.citations == [("F1_REGULATIONS", "A2.1.3")] and not result.unsupported


def test_a_section_letter_is_of_the_f1_regulations():  # Great Britain and Mexico 2026
    cited = parse_citations("Breach of Article B3.3.1 of the FIA Formula One Sporting Regulations.")
    assert cited.citations == [("F1_REGULATIONS", "B3.3.1")] and not cited.unsupported
    cited = parse_citations("Breach of Article C9.3 of the FIA Formula One Sporting Regulations.")
    assert cited.citations == [] and len(cited.unsupported) == 1


B, SPORTING, ISC_CODE = "F1_REGULATIONS", "F1_SPORTING_REGULATIONS", "ISC"
F1 = "of the FIA F1 Regulations."
YELLOW = "Appendix H, Article 2.5.5 b) of the International Sporting Code"


@pytest.mark.parametrize(
    ("infringement", "expected"),
    [
        (f"Breaches of Article B8.2.2 (read with B8.2.3), B3.5.3 {F1}", "B8.2.2 B8.2.3 B3.5.3"),
        (
            f"Breaches of Article B8.2.2 (in conjunction with B8.2.3), B3.4.3a and B3.5.4 {F1}",
            "B8.2.2 B8.2.3 B3.4.3a B3.5.4",
        ),
        (f"Breach of Article B8.2.2 (read with B8.2.3) & B3.5.3 {F1}", "B8.2.2 B8.2.3 B3.5.3"),
        (
            f"Breaches of Articles B8.2.2 a) and b) and f) (read with B8.2.3) {F1}",
            "B8.2.2a B8.2.2b B8.2.2f B8.2.3",
        ),
        (f"Alleged breach of Article B1.8.5 and/or B5.12.2.a {F1}", "B1.8.5 B5.12.2a"),
        (f"Alleged breaches of Article 1.8.5 {F1}", "B1.8.5"),
        ("Breach of Article B 5.13.2 of the Formula One Sporting Regulations.", "B5.13.2"),
    ],
)
def test_shortened_forms_of_2026(infringement, expected):
    found = parse_citations(infringement)
    assert found.citations == [(B, ref) for ref in expected.split()]
    assert found.unsupported == []


@pytest.mark.parametrize("article", ["B1.8.4b", "Article B 1.8.4b", "Article 1.8.4.b"])
def test_an_article_of_2026_after_one_of_the_code(article):
    found = parse_citations(f"Breaches of {YELLOW} and {article} {F1}")
    assert found.citations == [(ISC_CODE, "Appendix H, Article 2.5.5 b)"), (B, "B1.8.4b")]


@pytest.mark.parametrize("number", ["12.2.1 i)", "12.2.1 i"])
def test_an_article_of_the_code_after_one_of_its_appendix(number):
    found = parse_citations(
        f"Breach of Appendix L, Ch IV, Article 2 c) and {number} of the FIA International Sporting "
        "Code, failure to follow the Race Director’s Event Notes 19."
    )
    assert found.citations == [
        (ISC_CODE, "Appendix L, Chapter IV, Article 2 c)"),
        (ISC_CODE, "Article 12.2.1 i)"),
    ]


def test_read_with_outside_parentheses():
    found = parse_citations(
        "Breach of Article 30.4 b) read with 30.5 i) v) of the FIA Formula One Sporting "
        "Regulations."
    )
    assert found.citations == [(SPORTING, "30.4b"), (SPORTING, "30.5i.v")]


def test_a_technical_article_is_still_unsupported():
    found = parse_citations("Breach of Articles C5.12.6 and C5.12.7 of the FIA F1 Regulations.")
    assert found.citations == []
    assert found.unsupported


def test_a_number_without_letter_of_section_a_is_not_of_section_b():
    found = parse_citations("Breach of Article 1.2 of Section A of the FIA F1 Regulations.")
    assert (B, "B1.2") not in found.citations
