"""Scores the rankings of a system on one set and averages them (spec 05).

A ranking comes with the ids of the database: `article_id` for the golden set and `decision_id`
for the precedents. The golden set is scored twice: `strict`, the version in force on the day, and
`any_version` of the same article.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from src.eval.config import EvalConfig
from src.eval.golden import GoldenQuestion, Version
from src.eval.metrics import (
    Average,
    Retrieved,
    average,
    average_per_article,
    merge_repeated,
    score,
    without,
)
from src.eval.precedents import PrecedentQuestion

STRICT, ANY_VERSION = "strict", "any_version"


@dataclass(frozen=True)
class Scored:
    """One question with its metrics. It has no text, so it can be logged."""

    decision_id: int
    season: int
    articles: tuple[tuple[str, str], ...]  # the cited ones, for the average per article
    values: dict[str, float]
    results: tuple[tuple[int, ...], ...] = ()  # ids that each of the first results covers


@dataclass(frozen=True)
class Summary:
    per_question: dict[str, Average]
    per_article: dict[str, Average]


def score_golden(
    question: GoldenQuestion,
    ranking: Sequence[Retrieved],
    versions: Mapping[int, Version],
    config: EvalConfig,
    ks: Iterable[int] | None = None,
) -> Scored:
    ks = config.k if ks is None else tuple(ks)
    options = {"ks": ks, "main_k": config.main_k, "token_budget": config.token_budget}
    articles = tuple(dict.fromkeys((v.code, v.ref) for v in question.expected))
    values = {}
    for name, expected, key in (
        (STRICT, frozenset(question.expected), lambda version: version),
        (ANY_VERSION, frozenset(articles), lambda version: (version.code, version.ref)),
    ):
        keyed = [
            Retrieved(frozenset(key(versions[i]) for i in result.covers), result.tokens)
            for result in ranking
        ]
        found = score(keyed, expected, **options)
        values |= {f"{name}_{metric}": value for metric, value in found.items()}
    season = question.event_date.year
    return Scored(question.decision_id, season, articles, values, _ids(ranking, ks))


def score_precedents(
    question: PrecedentQuestion,
    ranking: Sequence[Retrieved],
    config: EvalConfig,
    ks: Iterable[int] | None = None,
) -> Scored:
    ks = config.k if ks is None else tuple(ks)
    ranking = without(ranking, question.decision_id)
    values = score(
        ranking,
        frozenset(question.relevant),
        ks=ks,
        main_k=config.main_k,
        token_budget=config.token_budget,
        one_result_per_item=True,
    )
    results = _ids(merge_repeated(ranking), ks)
    return Scored(
        question.decision_id, question.event_date.year, question.articles, values, results
    )


def _ids(ranking: Sequence[Retrieved], ks: Sequence[int]) -> tuple[tuple[int, ...], ...]:
    return tuple(tuple(sorted(result.covers)) for result in ranking[: max(ks)])


def summarise(rows: Sequence[Scored]) -> Summary:
    if not rows:
        raise ValueError("no questions to summarise")
    metrics = list(rows[0].values)
    return Summary(
        {name: average([row.values[name] for row in rows]) for name in metrics},
        {
            name: average_per_article((row.articles, row.values[name]) for row in rows)
            for name in metrics
        },
    )


def by_season(rows: Sequence[Scored]) -> dict[int, Summary]:
    seasons = sorted({row.season for row in rows})
    return {season: summarise([row for row in rows if row.season == season]) for season in seasons}


def show(value: Average) -> str:
    """`0.512 [0.48, 0.54]`"""
    if value.low is None:
        return f"{value.value:.3f} (n = {value.n})"
    return f"{value.value:.3f} [{value.low:.2f}, {value.high:.2f}]"
