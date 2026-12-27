"""Precedent set: which past decisions resemble an incident (spec 05).

The labels are weak: a decision is relevant to another when both cite an article with the same
`(code, ref)` and have the same type of penalty. It can be earlier or later, because the set
measures similarity. A decision is never relevant to itself, and one with no precedent has no
question. The question is the one of the golden set.

The version and the `resolution` of a citation do not matter here: the label only says that the
stewards applied the same rule. The same rule with its numbers from before and from 2026
(`34.14a`, `B1.6.2a`) is not matched until E9.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from src.eval.golden import question_text, references_left

Article = tuple[str, str]  # (code, ref)


@dataclass(frozen=True)
class PenalisedDecision:
    decision_id: int
    event_date: date | None
    penalty_type: str
    fact: str | None
    reason: str | None


@dataclass(frozen=True)
class PrecedentQuestion:
    decision_id: int
    event_date: date
    text: str
    articles: tuple[Article, ...]  # the ones it cites, for the average per article
    relevant: tuple[int, ...]  # decision ids


def build_precedents(
    decisions: Iterable[PenalisedDecision], citations: Iterable[tuple[int, str, str]]
) -> list[PrecedentQuestion]:
    """The questions, by decision id. Each citation is `(decision_id, code, ref)`."""
    decisions = sorted(decisions, key=lambda d: d.decision_id)
    penalty = {decision.decision_id: decision.penalty_type for decision in decisions}
    cited: dict[int, set[Article]] = defaultdict(set)
    similar: dict[tuple[Article, str], set[int]] = defaultdict(set)
    for decision_id, code, ref in citations:
        cited[decision_id].add((code, ref))
        similar[(code, ref), penalty[decision_id]].add(decision_id)
    questions = []
    for decision in decisions:
        own = decision.decision_id
        articles = tuple(sorted(cited[own]))
        relevant = set().union(*(similar[article, decision.penalty_type] for article in articles))
        relevant.discard(own)
        text = question_text(decision.fact, decision.reason)
        # without a date it cannot be in the tuning split or in the held-out one
        if not relevant or not text or decision.event_date is None:
            continue
        if left := references_left(text, (ref for _, ref in articles)):
            raise ValueError(f"The question of decision {own} still has {left}")
        questions.append(
            PrecedentQuestion(own, decision.event_date, text, articles, tuple(sorted(relevant)))
        )
    return questions


def read_precedents(conn) -> list[PrecedentQuestion]:
    decisions = conn.execute(
        "select decision_id, event_date, penalty_type, fact, reason from v_decisions"
    ).fetchall()
    citations = conn.execute("select decision_id, code, ref from v_decision_citations").fetchall()
    return build_precedents([PenalisedDecision(*row) for row in decisions], citations)
