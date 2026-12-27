"""Retrieval metrics of the evaluation (spec 05).

Every system returns a ranked list of sources. Each one is a `Retrieved`: the items it covers and
the tokens of its text. An item is what the question expects, so the same functions serve both
sets:
- golden, `strict`: an article version, such as `(code, ref, from)`;
- golden, `any_version`: `(code, ref)`;
- precedents: the id of a decision.

An item counts once, at the first position that covers it. A chunk that covers nothing, such as a
source invented by a model, keeps its position and is a wrong result.
"""

from collections import defaultdict
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from math import log2, sqrt
from statistics import NormalDist, fmean, stdev

Z_95 = NormalDist().inv_cdf(0.975)


@dataclass(frozen=True)
class Retrieved:
    covers: frozenset[Hashable]
    tokens: int = 0


def without(ranking: Sequence[Retrieved], item: Hashable) -> list[Retrieved]:
    """The ranking without the source of the question, which is never a precedent of itself."""
    return [result for result in ranking if item not in result.covers]


def merge_repeated(ranking: Sequence[Retrieved]) -> list[Retrieved]:
    """Several chunks of one decision become one result, at their best position. Only for
    rankings of decisions: two chunks of a regulation are two results."""
    seen: set[frozenset[Hashable]] = set()
    merged = []
    for result in ranking:
        if result.covers and result.covers in seen:
            continue
        seen.add(result.covers)
        merged.append(result)
    return merged


def first_positions(ranking: Sequence[Retrieved], expected: frozenset[Hashable]) -> list[int]:
    """The position, from 1, of the first result that covers each expected item it finds."""
    positions: dict[Hashable, int] = {}
    for position, result in enumerate(ranking, start=1):
        for item in result.covers & expected:
            positions.setdefault(item, position)
    return sorted(positions.values())


def recall(ranking: Sequence[Retrieved], expected: frozenset[Hashable], k: int) -> float:
    _require(expected)
    return len(first_positions(ranking[:k], expected)) / len(expected)


def capped_recall(ranking: Sequence[Retrieved], expected: frozenset[Hashable], k: int) -> float:
    """Recall over the most that k results of one item each could find, so that a perfect list
    scores 1 even when there are more than k expected items."""
    _require(expected)
    found = len(first_positions(ranking[:k], expected))
    return min(1.0, found / min(k, len(expected)))


def reciprocal_rank(ranking: Sequence[Retrieved], expected: frozenset[Hashable], k: int) -> float:
    _require(expected)
    positions = first_positions(ranking[:k], expected)
    return 1 / positions[0] if positions else 0.0


def ndcg(ranking: Sequence[Retrieved], expected: frozenset[Hashable], k: int) -> float:
    """The ideal list has one expected item in each position. A `fixed` chunk can cover several
    at once and beat it, so the result is capped at 1."""
    _require(expected)
    gained = sum(1 / log2(position + 1) for position in first_positions(ranking[:k], expected))
    ideal = sum(1 / log2(position + 1) for position in range(1, min(k, len(expected)) + 1))
    return min(1.0, gained / ideal)


def recall_in_budget(
    ranking: Sequence[Retrieved], expected: frozenset[Hashable], budget: int
) -> float:
    """Recall of the results that fit, in order, in `budget` tokens. It stops at the first one
    that does not fit. Use the ranking before `merge_repeated`: a repeated text also takes room."""
    _require(expected)
    used = 0
    kept = []
    for result in ranking:
        used += result.tokens
        if used > budget:
            break
        kept.append(result)
    return recall(kept, expected, len(kept))


def exact_match(answer: object, expected: object) -> float:
    """1 if the answer is the expected value. For the answers computed by SQL (E8.2); a ranking
    has no exact match."""
    return float(answer == expected)


def score(
    ranking: Sequence[Retrieved],
    expected: frozenset[Hashable],
    *,
    ks: Iterable[int],
    main_k: int,
    token_budget: int,
    one_result_per_item: bool = False,
) -> dict[str, float]:
    """Every metric of one question. `one_result_per_item` is for the rankings of decisions."""
    ranked = merge_repeated(ranking) if one_result_per_item else ranking
    values = {}
    for k in ks:
        values[f"recall_at_{k}"] = recall(ranked, expected, k)
        values[f"capped_recall_at_{k}"] = capped_recall(ranked, expected, k)
        values[f"ndcg_at_{k}"] = ndcg(ranked, expected, k)
    values[f"mrr_at_{main_k}"] = reciprocal_rank(ranked, expected, main_k)
    values[f"recall_in_{token_budget}_tokens"] = recall_in_budget(ranking, expected, token_budget)
    return values


@dataclass(frozen=True)
class Average:
    value: float
    low: float | None  # 95 % confidence interval; None with fewer than two values
    high: float | None
    n: int


def average(values: Sequence[float]) -> Average:
    """Mean and its normal 95 % interval, kept between 0 and 1 like the metrics."""
    if not values:
        raise ValueError("no values to average")
    mean = fmean(values)
    if len(values) < 2:
        return Average(mean, None, None, len(values))
    margin = Z_95 * stdev(values) / sqrt(len(values))
    return Average(mean, max(0.0, mean - margin), min(1.0, mean + margin), len(values))


def average_per_article(rows: Iterable[tuple[Iterable[Hashable], float]]) -> Average:
    """Mean of the means of each cited article, so that a very common one does not hide the rest.
    Each row has the articles a question cites and its value; it counts in every one of them. The
    interval and `n` are over articles, not questions."""
    by_article = defaultdict(list)
    for articles, value in rows:
        for article in set(articles):
            by_article[article].append(value)
    return average([fmean(values) for values in by_article.values()])


def _require(expected: frozenset[Hashable]) -> None:
    if not expected:
        raise ValueError("a question without expected items cannot be scored")
