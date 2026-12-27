from datetime import date

import pytest

from src.eval.precedents import PenalisedDecision, build_precedents

SPORTING, ISC = "F1_SPORTING_REGULATIONS", "ISC"


def _decision(decision_id, penalty="time_penalty", day=date(2025, 5, 25), **values):
    text = {"fact": f"Incident {decision_id}.", "reason": None, **values}
    return PenalisedDecision(decision_id, day, penalty, **text)


def _relevant(decisions, citations):
    return {q.decision_id: q.relevant for q in build_precedents(decisions, citations)}


def test_the_same_article_and_penalty_before_and_after():
    decisions = [
        _decision(1, day=date(2023, 3, 5)),
        _decision(2, day=date(2024, 3, 2)),
        _decision(3, day=date(2025, 3, 16)),
    ]
    citations = [(number, SPORTING, "33.4") for number in (1, 2, 3)]
    assert _relevant(decisions, citations) == {1: (2, 3), 2: (1, 3), 3: (1, 2)}


def test_a_decision_is_never_relevant_to_itself():
    # it shares two articles with the other one, and both lists contain it
    citations = [(1, SPORTING, "33.4"), (1, ISC, "Article 12.2.1 i)")]
    citations += [(2, code, ref) for _, code, ref in citations]
    assert _relevant([_decision(1), _decision(2)], citations) == {1: (2,), 2: (1,)}


def test_a_decision_with_no_precedent_is_left_out():
    decisions = [_decision(1), _decision(2), _decision(3), _decision(4, penalty="fine")]
    citations = [
        (1, SPORTING, "33.4"),
        (2, SPORTING, "33.4"),
        (3, SPORTING, "40.9"),  # another article
        (4, SPORTING, "33.4"),  # another penalty
    ]
    assert _relevant(decisions, citations) == {1: (2,), 2: (1,)}


def test_one_article_in_common_is_enough():
    citations = [
        (1, SPORTING, "33.4"),
        (1, ISC, "Article 12.2.1 i)"),
        (2, SPORTING, "33.4"),
        (3, ISC, "Article 12.2.1 i)"),
    ]
    relevant = _relevant([_decision(1), _decision(2), _decision(3)], citations)
    assert relevant == {1: (2, 3), 2: (1,), 3: (1,)}


def test_the_code_is_part_of_the_article():
    citations = [(1, SPORTING, "33.4"), (2, "F1_REGULATIONS", "33.4")]
    assert _relevant([_decision(1), _decision(2)], citations) == {}


def test_a_decision_without_citations_text_or_date():
    decisions = [
        _decision(1),
        _decision(2, fact=None),  # no question, but it is still a precedent of the first
        _decision(3, day=None),
        _decision(4),
    ]
    citations = [(number, SPORTING, "33.4") for number in (1, 2, 3)]
    assert _relevant(decisions, citations) == {1: (2, 3)}


def test_the_question_has_no_references_and_keeps_its_articles():
    decisions = [_decision(1, fact="A breach of Article 33.4."), _decision(2)]
    citations = [(1, SPORTING, "33.4"), (1, ISC, "Article 5"), (2, SPORTING, "33.4")]
    question = build_precedents(decisions, citations)[0]
    assert question.text == "A breach of the regulations."
    assert question.articles == ((SPORTING, "33.4"), (ISC, "Article 5"))


def test_a_question_that_gives_the_answer_away_fails():
    decisions = [_decision(1, fact="The text of 33.4 is clear."), _decision(2)]
    with pytest.raises(ValueError, match="33.4"):
        build_precedents(decisions, [(1, SPORTING, "33.4"), (2, SPORTING, "33.4")])
