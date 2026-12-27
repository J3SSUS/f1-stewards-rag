"""Every expected number here was worked out by hand; the comments show how."""

import pytest

from src.eval.metrics import (
    Retrieved,
    average,
    average_per_article,
    capped_recall,
    exact_match,
    merge_repeated,
    ndcg,
    recall,
    recall_in_budget,
    reciprocal_rank,
    score,
    without,
)


def ranking(*results, tokens=0):
    """Each result is a string with one letter per item it covers; "" covers nothing."""
    return [Retrieved(frozenset(result), tokens) for result in results]


ABC = frozenset("abc")
MIXED = ranking("x", "a", "y", "b", "z", "c")  # expected items at 2, 4 and 6


@pytest.mark.parametrize(("k", "value"), [(1, 0), (2, 1 / 3), (5, 2 / 3), (6, 1), (20, 1)])
def test_recall(k, value):
    assert recall(MIXED, ABC, k) == pytest.approx(value)


def test_capped_recall_divides_by_what_fits_in_k():
    assert capped_recall(MIXED, ABC, 2) == pytest.approx(1 / 2)  # 1 found of 2 possible
    assert capped_recall(MIXED, ABC, 5) == pytest.approx(2 / 3)  # the same as recall


def test_a_perfect_list_with_more_precedents_than_k():
    expected = frozenset(range(315))
    results = [Retrieved(frozenset([number])) for number in range(10)]
    assert recall(results, expected, 10) == pytest.approx(10 / 315)
    assert capped_recall(results, expected, 10) == 1
    assert ndcg(results, expected, 10) == pytest.approx(1)


def test_reciprocal_rank():
    assert reciprocal_rank(MIXED, ABC, 10) == 1 / 2
    assert reciprocal_rank(MIXED, frozenset("c"), 10) == pytest.approx(1 / 6)
    assert reciprocal_rank(MIXED, frozenset("c"), 5) == 0


def test_ndcg():
    # DCG = 1/log2(3) + 1/log2(5) = 0.63093 + 0.43068 = 1.06161
    # ideal = 1 + 0.63093 + 1/log2(4) = 2.13093
    assert ndcg(MIXED, ABC, 5) == pytest.approx(0.49819, abs=1e-5)
    assert ndcg(ranking("a", "b", "c"), ABC, 5) == pytest.approx(1)
    assert ndcg(ranking("x", "y"), ABC, 5) == 0


def test_an_item_counts_once_at_its_first_position():
    repeated = ranking("a", "a", "a")
    assert recall(repeated, ABC, 3) == pytest.approx(1 / 3)
    assert ndcg(repeated, ABC, 3) == pytest.approx(1 / 2.13093, abs=1e-5)


def test_a_chunk_that_covers_several_items():
    both = ranking("ab")
    assert recall(both, ABC, 1) == pytest.approx(2 / 3)
    assert capped_recall(both, ABC, 1) == 1  # 2 found, 1 possible
    assert ndcg(both, frozenset("ab"), 5) == 1  # (1 + 1) / 1.63093, capped


def test_an_invented_source_keeps_its_position():
    assert reciprocal_rank(ranking("", "", "a"), ABC, 10) == pytest.approx(1 / 3)
    assert len(merge_repeated(ranking("", "", "a"))) == 3


def test_a_decision_in_several_chunks_counts_once_at_its_best_position():
    results = ranking("x", "x", "a", "x", "a", "b")
    assert merge_repeated(results) == ranking("x", "a", "b")
    assert recall(merge_repeated(results), ABC, 3) == pytest.approx(2 / 3)


def test_the_source_is_removed():
    assert without(ranking("s", "a", "s", "b"), "s") == ranking("a", "b")


def test_recall_in_budget():
    results = [
        Retrieved(frozenset("a"), 900),
        Retrieved(frozenset("x"), 1000),
        Retrieved(frozenset("b"), 100),  # 2,000 in total: it still fits
        Retrieved(frozenset("c"), 1),
    ]
    assert recall_in_budget(results, ABC, 2000) == pytest.approx(2 / 3)
    assert recall_in_budget(results, ABC, 1999) == pytest.approx(1 / 3)
    assert recall_in_budget(results, ABC, 899) == 0


def test_the_budget_stops_at_the_first_result_that_does_not_fit():
    results = [Retrieved(frozenset("x"), 3000), Retrieved(frozenset("a"), 10)]
    assert recall_in_budget(results, ABC, 2000) == 0


def test_exact_match():
    assert exact_match(12, 12) == 1
    assert exact_match(12, 13) == 0


def test_score_has_every_metric():
    values = score(MIXED, ABC, ks=(1, 5), main_k=5, token_budget=2000)
    assert values == pytest.approx(
        {
            "recall_at_1": 0,
            "capped_recall_at_1": 0,
            "ndcg_at_1": 0,
            "recall_at_5": 2 / 3,
            "capped_recall_at_5": 2 / 3,
            "ndcg_at_5": 0.49819,
            "mrr_at_5": 1 / 2,
            "recall_in_2000_tokens": 1,
        },
        abs=1e-5,
    )


def test_score_of_decisions_merges_for_k_but_not_for_the_budget():
    results = ranking("x", "x", "a", tokens=1000)
    values = score(results, ABC, ks=(2,), main_k=2, token_budget=2000, one_result_per_item=True)
    assert values["recall_at_2"] == pytest.approx(1 / 3)  # "x" takes one position
    assert values["mrr_at_2"] == 1 / 2
    assert values["recall_in_2000_tokens"] == 0  # but the text of its two chunks fills the room


def test_a_question_without_expected_items_fails():
    with pytest.raises(ValueError, match="expected"):
        recall(MIXED, frozenset(), 5)


def test_average_and_its_interval():
    # variance = (0.09 + 0.01 + 0.01 + 0.09) / 3 = 0.066667, deviation = 0.258199
    # margin = 1.95996 * 0.258199 / 2 = 0.253030
    result = average([0.2, 0.4, 0.6, 0.8])
    assert result.value == pytest.approx(0.5)
    assert result.low == pytest.approx(0.24697, abs=1e-5)
    assert result.high == pytest.approx(0.75303, abs=1e-5)
    assert result.n == 4


def test_the_interval_stays_between_0_and_1():
    # mean 0.75, deviation 0.5, margin 1.95996 * 0.25 = 0.48999
    result = average([1, 1, 1, 0])
    assert result.low == pytest.approx(0.26001, abs=1e-5)
    assert result.high == 1


def test_one_value_has_no_interval():
    result = average([0.4])
    assert (result.value, result.low, result.high, result.n) == (0.4, None, None, 1)


def test_nothing_to_average_fails():
    with pytest.raises(ValueError, match="no values"):
        average([])


def test_average_per_article():
    # common: (1 + 1 + 1 + 0) / 4 = 0.75; rare: 0. The question that cites both counts in both.
    rows = [(["common"], 1), (["common"], 1), (["common"], 1), (["common", "rare"], 0)]
    result = average_per_article(rows)
    assert result.value == pytest.approx(0.375)
    assert result.n == 2
    assert average([value for _, value in rows]).value == 0.75
