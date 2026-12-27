import random
from datetime import date

import pytest

from src.index.config import FixedConfig
from src.index.fixed import (
    FixedChunk,
    Issue,
    build_fixed,
    cut_issue,
    issue_text,
    reading_order,
    spans,
)
from src.index.headers import ArticleVersion, Decision


def _article(article_id, ref, text, title=None, code="F1_REGULATIONS"):
    return ArticleVersion(article_id, code, None, ref, None, title, text, date(2026, 1, 1), None)


def _decision(fact, reason):
    return Decision(
        7, 2026, "Monaco Grand Prix", None, fact, reason, "Fine.", "fine", None, None, False,
        "in_force",
    )  # fmt: skip


@pytest.fixture
def issue():
    """200 articles of random lengths, some longer than a chunk."""
    rng = random.Random(1)
    words = "car driver pit lane\nsteward unsafe release of the competition".split(" ")
    return Issue(
        3,
        tuple(
            _article(100 + i, f"B1.{i}", " ".join(rng.choices(words, k=rng.randint(1, 120))))
            for i in range(200)
        ),
    )


@pytest.mark.parametrize(("chars", "overlap"), [(2000, 0), (2000, 300), (200, 0), (200, 50)])
def test_size_overlap_and_whole_words(issue, chars, overlap):
    text, _ = issue_text(issue)
    cuts = list(spans(text, FixedConfig(chars=chars, overlap=overlap)))
    assert cuts[0][0] == 0
    assert cuts[-1][1] == len(text)
    assert all(end - start <= chars for start, end in cuts)
    for (_, end), (start, _) in zip(cuts, cuts[1:], strict=False):
        assert text[end - 1].isspace()
        assert start == 0 or text[start - 1].isspace()
        # one word less than the overlap at most, and exactly nothing without it
        assert overlap - len("competition") - 1 <= end - start <= overlap


@pytest.mark.parametrize("chars", [2000, 150])
def test_joining_the_chunks_without_overlap_gives_back_the_text(issue, chars):
    chunks = cut_issue(issue, FixedConfig(chars=chars, overlap=0))
    assert "".join(chunk.text for chunk in chunks) == issue_text(issue)[0]
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))


def test_a_chunk_is_as_long_as_it_can():
    assert list(spans("aaa bbb ccc", FixedConfig(chars=8, overlap=0))) == [(0, 8), (8, 11)]
    assert list(spans("aaa bbb ccc", FixedConfig(chars=7, overlap=0))) == [(0, 4), (4, 11)]
    assert list(spans("aaa bbb", FixedConfig(chars=7, overlap=0))) == [(0, 7)]
    assert list(spans("", FixedConfig(chars=7, overlap=0))) == []


def test_the_overlap_starts_at_a_word():
    text = "one two three four"
    cuts = list(spans(text, FixedConfig(chars=14, overlap=8)))
    assert [text[start:end] for start, end in cuts] == ["one two three ", "three four"]


@pytest.mark.parametrize("overlap", [0, 5])
def test_a_word_longer_than_a_chunk_is_cut_and_the_text_is_complete(overlap):
    text = "a " + "x" * 35 + " b"
    cuts = list(spans(text, FixedConfig(chars=10, overlap=overlap)))
    assert all(0 < end - start <= 10 for start, end in cuts)
    assert set().union(*(range(start, end) for start, end in cuts)) == set(range(len(text)))


@pytest.mark.parametrize(("chars", "overlap"), [(2000, 300), (150, 40)])
def test_each_chunk_lists_exactly_the_articles_it_overlaps(issue, chars, overlap):
    config = FixedConfig(chars=chars, overlap=overlap)
    text, places = issue_text(issue)
    owner = {}  # each character that is not a space -> its article
    for start, end, article_id in places:
        owner |= {i: article_id for i in range(start, end) if not text[i].isspace()}
    chunks = cut_issue(issue, config)
    for (start, end), chunk in zip(spans(text, config), chunks, strict=True):
        expected = dict.fromkeys(owner[i] for i in range(start, end) if i in owner)
        assert chunk.article_ids == tuple(expected)
    assert {i for chunk in chunks for i in chunk.article_ids} == set(range(100, 300))


def test_the_text_of_an_issue():
    articles = (
        _article(3, "B1.1.1a", "The driver."),
        _article(1, "B1.1", "Officials", title="Officials"),
        _article(2, "B1.1.1", "These are:", title="Stewards"),
        _article(4, "B1.1.2", ""),
    )
    text, places = issue_text(Issue(1, articles))
    assert text == "B1.1 Officials\nB1.1.1 Stewards\nThese are:\nB1.1.1a The driver.\nB1.1.2"
    assert [text[start:end].split()[0] for start, end, _ in places] == [
        "B1.1", "B1.1.1", "B1.1.1a", "B1.1.2",
    ]  # fmt: skip
    assert [article_id for _, _, article_id in places] == [1, 2, 3, 4]


@pytest.mark.parametrize(
    "refs",
    [
        ["B1", "B1.6", "B1.6.2", "B1.6.2a", "B1.6.2b", "B1.9", "B1.10", "B2"],
        ["34", "34.14", "34.14a", "34.14i", "34.14i.i", "34.14i.iv", "34.14i.v", "34.14i.ix",
         "34.14i.xii", "34.14i.xiv", "34.14v", "34.15"],
        ["Article 2", "Article 2.3.6 a)", "Article 2.3.6 a) ii)", "Article 2.3.6 b)",
         "Article 2.3.6.1", "Article 12.2.1"],
        ["Appendix L, Chapter III, Article 9", "Appendix L, Chapter IV, Article 2",
         "Appendix L, Chapter IV, Article 2 d)", "Appendix L, Chapter IV, Article 10"],
    ],
)  # fmt: skip
def test_reading_order(refs):
    articles = [_article(len(refs) - i, ref, "") for i, ref in enumerate(refs)]
    random.Random(2).shuffle(articles)
    assert [article.ref for article in sorted(articles, key=reading_order)] == refs


def test_the_guidelines_keep_the_order_in_which_they_were_stored():
    names = ["Penalties, Speeding", "Penalties, Impeding"]
    articles = [_article(i, ref, "", code="GUIDELINES") for i, ref in enumerate(names)]
    assert [a.ref for a in sorted(articles[::-1], key=reading_order)] == names


def test_a_decision_is_cut_on_its_own():
    config = FixedConfig(chars=20, overlap=0)
    chunks = build_fixed([], [_decision("Unsafe release.", "Car 4 was released.")], config)
    assert chunks == [
        FixedChunk(None, 7, 0, "Unsafe release.\nCar "),
        FixedChunk(None, 7, 1, "4 was released."),
    ]
