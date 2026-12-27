"""Which questions are for tuning, which are held out and which ones long context answers (spec 05).

The split is by event: every question of an event is on the same side. The held-out events are
only for the final report, never to choose a setting.
"""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from src.common.refs import F1_REGULATIONS
from src.eval.golden import GoldenQuestion
from src.eval.precedents import PrecedentQuestion

TUNING, HELD_OUT = "tuning", "held_out"
SEED = 2026  # of the long-context sample; it is written next to the ids

Question = GoldenQuestion | PrecedentQuestion


@dataclass(frozen=True)
class Period:
    """Days in which a regulation issue is in force, both included."""

    start: date
    end: date | None

    def __contains__(self, day: date) -> bool:
        return self.start <= day and (self.end is None or day <= self.end)


def split_of(day: date, held_out_from: date) -> str:
    return HELD_OUT if day >= held_out_from else TUNING


def without_repeated[Q: Question](questions: Iterable[Q]) -> list[Q]:
    """One question per text, the one of the earliest decision, by decision id. Since tuning goes
    first, no held-out question has the text of one used for tuning."""
    kept: dict[str, Q] = {}
    for question in sorted(questions, key=lambda q: (q.event_date, q.decision_id)):
        kept.setdefault(question.text, question)
    return sorted(kept.values(), key=lambda q: q.decision_id)


def sample(decision_ids: Iterable[int], size: int, seed: int = SEED) -> list[int]:
    """Random but always the same: the ids are sorted by their hash, so a new decision changes at
    most one of them. The first ones are the pilot."""

    def place(decision_id: int) -> str:
        return hashlib.sha256(f"{seed}:{decision_id}".encode()).hexdigest()

    return sorted(decision_ids, key=place)[:size]


def golden_candidates(
    questions: Iterable[GoldenQuestion], held_out_from: date, periods: Iterable[Period]
) -> list[int]:
    """Tuning questions that one issue of Section B can answer: it was in force that day, and it
    has every expected article."""
    periods = list(periods)
    return [
        question.decision_id
        for question in questions
        if split_of(question.event_date, held_out_from) == TUNING
        and any(question.event_date in period for period in periods)
        and all(v.code == F1_REGULATIONS and v.ref.startswith("B") for v in question.expected)
    ]


def precedent_candidates(
    questions: Iterable[PrecedentQuestion], held_out_from: date, season_ids: set[int]
) -> list[int]:
    """Tuning questions of the season with at least one precedent in it: the prompt has only the
    decisions of that season, `season_ids`."""
    return [
        question.decision_id
        for question in questions
        if question.decision_id in season_ids
        and split_of(question.event_date, held_out_from) == TUNING
        and not season_ids.isdisjoint(question.relevant)
    ]
