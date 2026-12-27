"""The sentences are invented, with the spellings found in the documents."""

from datetime import date

import pytest

from src.eval.golden import (
    Citation,
    CitedDecision,
    Version,
    build_golden,
    question_text,
    references_left,
)

DAY = date(2025, 5, 25)


@pytest.mark.parametrize(
    "reference",
    [
        "Article 28.3",
        "article 40.9 b)",
        "Art.55.1 (b)",
        "Art 48.1.c of the FIA Formula Sporting Regulations",
        "Article Article B3.5.3b of the FIA F1 Regulations",
        "Article B8.2 8b of the FIA F1 Regulations",
        "Article B8.2.9b.iv of the 2026 FIA F1 Regulations",
        "Article 12.2.1.L of the FIA International Sporting Code",
        "Article 33.3 i) iii)",
        "Articles 28.3 and 29.2 of the FIA Formula One Sporting Regulations",
        "Article B3.5.3 a. and B8.2.8 of the FIA F1 Regulations",
        "Appendix L, Chapter IV, Article 2 d) of the International Sporting Code",
        "Appendix L Chp IV Rule 2",
        "Art 2.5.4.1 b of Cpt IV of Appendix H of the International Sporting Code",
        "ISC Article 11.9.3",
        "Article 33.4 of the Sporting Regulations and Appendix L, Chapter IV, Article 2 c) of the"
        " International Sporting Code and B1.8.6 of the FIA F1 Regulations",
        "B1.6.2a",
        "28.3, 29.2, 32.4 and 42.3 d)",
    ],
)
def test_a_reference_becomes_neutral_and_the_sentence_stays_whole(reference):
    text = question_text(f"This is a breach of {reference}. The car was released.", None)
    assert text == "This is a breach of the regulations. The car was released."


@pytest.mark.parametrize(
    "text",
    [
        "Car 4 exceeded the limit of 80 km/h by 12.4 km/h.",
        "The limit was exceeded by 0.3 km/h under 60.5 km/h.",
        "The driver did not stay under 1:32.5 between the lines.",
        "The driver lost 2.5 seconds with 3 laps to go.",
        "Car 14 did not follow item 12.3 of the Event Notes.",
        "The F1 cars below left the track at turn 9.",
    ],
)
def test_other_numbers_stay(text):
    assert question_text(text, None) == text


def test_a_word_after_the_number_is_not_its_letter():
    text = question_text("Under Article 28.3 a penalty applies.", None)
    assert text == "Under the regulations a penalty applies."


def test_the_word_article_becomes_rule():
    text = question_text("It refers to other articles.", "The Article is clear.")
    assert text == "It refers to other rules. The rule is clear."


def test_a_reference_that_starts_a_sentence():
    text = question_text("It was unsafe. Article 34.14 a) forbids it.", None)
    assert text == "It was unsafe. The regulations forbids it."
    text = question_text("“It was unsafe.” Article 34.14 a) forbids it.", None)
    assert text == "“It was unsafe.” The regulations forbids it."


def test_fact_and_reason_go_in_one_line():
    assert question_text("Unsafe\n release. ", "Car 4\u00a0was  released.") == (
        "Unsafe release. Car 4 was released."
    )
    assert question_text("Unsafe release.", None) == "Unsafe release."


def test_references_left():
    assert references_left("Breach of the regulations at 34.1 km/h.", ["34.1a"]) == []
    assert references_left("See 34.14 for it.", ["34.14a"]) == ["34.14"]
    assert references_left("The article says B1.6.2a.", []) == ["article", "B1.6.2a"]


def _decision(decision_id=1, fact="Car 4 was released in breach of Article 34.14 a)."):
    return CitedDecision(decision_id, DAY, fact, None)


def _citation(decision_id=1, ref="34.14a", resolution="exact", start=date(2025, 4, 30), end=None):
    version = Version("F1_SPORTING_REGULATIONS", ref, start)
    return Citation(decision_id, resolution, version, end)


def test_a_question_and_its_expected_versions():
    [question] = build_golden([_decision()], [_citation(ref="40.9"), _citation()])
    assert question.text == "Car 4 was released in breach of the regulations."
    assert question.event_date == DAY
    assert [version.ref for version in question.expected] == ["34.14a", "40.9"]
    assert question.expected[0].start == date(2025, 4, 30)


@pytest.mark.parametrize("resolution", ["uncertain", "parent", "unresolved"])
def test_a_decision_with_a_doubtful_citation_is_left_out(resolution):
    doubtful = _citation(ref="40.9", resolution=resolution)
    if resolution == "unresolved":
        doubtful = Citation(1, resolution, None)
    citations = [_citation(), doubtful, _citation(decision_id=2)]
    questions = build_golden([_decision(2), _decision(1)], citations)
    assert [question.decision_id for question in questions] == [2]


def test_a_decision_without_citations_or_text_is_left_out():
    assert build_golden([_decision()], []) == []
    assert build_golden([_decision(fact=None)], [_citation()]) == []


def test_the_last_day_in_force_is_included():
    assert build_golden([_decision()], [_citation(start=DAY, end=DAY)])


@pytest.mark.parametrize(
    "dates",
    [{"start": date(2025, 5, 26)}, {"start": date(2025, 1, 1), "end": date(2025, 5, 24)}],
)
def test_a_version_that_was_not_in_force_fails(dates):
    with pytest.raises(ValueError, match="not in force"):
        build_golden([_decision()], [_citation(**dates)])


def test_a_question_that_gives_the_answer_away_fails():
    with pytest.raises(ValueError, match="34.14"):
        build_golden([_decision(fact="The text of 34.14 is clear.")], [_citation()])
