import json
from datetime import date

import numpy as np
import pytest

from src.eval import chunking
from src.eval.config import load_eval_config
from src.eval.evaluate import Scored, by_season, score_golden, score_precedents, summarise
from src.eval.golden import GoldenQuestion, Version
from src.eval.metrics import Retrieved
from src.eval.precedents import PrecedentQuestion
from src.eval.run import GOLDEN, PRECEDENTS, Material, best_fixed, run_chunking
from src.eval.vectors import VectorFile, embed_missing
from src.index.config import load_index_config
from src.index.embedder import Usage
from src.index.fixed import Issue
from src.index.headers import ArticleVersion, Decision
from tests.index.fake_client import FakeClient, fake_vector

CONFIG, INDEX = load_eval_config(), load_index_config()
EMBEDDING = INDEX.embedding.model_copy(update={"batch_size": 2})
DAY = date(2026, 7, 5)


def _article(article_id, ref, text, start=date(2026, 1, 1)):
    return ArticleVersion(article_id, "F1_REGULATIONS", "B", ref, None, None, text, start, None)


def _decision(decision_id, fact):
    return Decision(
        decision_id, 2026, "Monaco Grand Prix", None, fact, None, "Fine.", "fine", None, None,
        False, "in_force",
    )  # fmt: skip


ARTICLES = [
    _article(1, "B1.1", "Pit lane speed."),
    _article(2, "B1.2", ""),
    _article(3, "B1.3", "F"),
]
DECISIONS = [_decision(8, "Speeding."), _decision(9, "Unsafe release.")]


@pytest.fixture
def material():
    issues = [Issue(1, tuple(ARTICLES))]
    versions = {a.article_id: Version(a.code, a.ref, a.in_force_from) for a in ARTICLES}
    golden = GoldenQuestion(8, DAY, "Speeding.", (versions[1],))
    precedent = PrecedentQuestion(8, DAY, "Speeding.", (("F1_REGULATIONS", "B1.1"),), (9,))
    return Material(
        {GOLDEN: [golden], PRECEDENTS: [precedent]},
        versions,
        {
            name: chunking.build_variant(name, issues, ARTICLES, DECISIONS, INDEX)
            for name in chunking.VARIANTS
        },
    )


def test_the_variants(material):
    fixed = material.variants["fixed"]
    assert fixed[0].text == "B1.1 Pit lane speed.\nB1.2\nB1.3 F"
    assert fixed[0].article_ids == (1, 2, 3)
    structure = material.variants["structure"]
    assert structure[0].text.startswith("F1 Regulations, Section B")
    assert [chunk.decision_id for chunk in structure] == [None, None, None, 8, 9]
    bare = material.variants["structure_no_header"]
    assert [chunk.text for chunk in bare[:2]] == ["Pit lane speed.", "F"]  # the empty one is out
    assert [chunk.article_ids for chunk in bare[:2]] == [(1,), (3,)]
    with pytest.raises(ValueError, match="Unknown"):
        chunking.build_variant("other", [], [], [], INDEX)


def test_vectors_are_paid_once_and_survive(tmp_path):
    texts = ["a", "b", "a", "c"]
    client, usage = FakeClient(), Usage()
    embed_missing(VectorFile(tmp_path, EMBEDDING), texts, client, usage)
    assert (usage.chunks, usage.tokens) == (3, 30)
    again = VectorFile(tmp_path, EMBEDDING)
    assert again.missing([*texts, "d"]) == ["d"]
    expected = np.array([fake_vector(text) for text in texts])
    assert np.allclose(again.matrix(texts), expected)


def test_a_run_that_fails_keeps_what_it_paid_for(tmp_path):
    texts = [str(number) for number in range(20)]  # 10 batches, in groups of 4
    usage = Usage()
    with pytest.raises(ConnectionError):
        embed_missing(VectorFile(tmp_path, EMBEDDING), texts, FakeClient(fail_at=7), usage)
    left = VectorFile(tmp_path, EMBEDDING).missing(texts)
    assert len(left) == 20 - usage.chunks
    assert 8 <= usage.chunks < 16
    embed_missing(VectorFile(tmp_path, EMBEDDING), texts, FakeClient(), usage)
    assert usage.chunks == 20
    vectors = VectorFile(tmp_path, EMBEDDING).matrix(texts)
    assert np.allclose(vectors, np.array([fake_vector(text) for text in texts]))


def test_a_batch_without_its_hashes_is_dropped(tmp_path):
    file = VectorFile(tmp_path, EMBEDDING)
    file.add(["a"], [fake_vector("a")])
    with (file.directory / "vectors.f32").open("ab") as vectors:
        vectors.write(b"\0" * 5000)  # the run stopped while it wrote the next batch
    again = VectorFile(tmp_path, EMBEDDING)
    assert again.missing(["a", "b"]) == ["b"]
    again.add(["b"], [fake_vector("b")])
    assert np.allclose(VectorFile(tmp_path, EMBEDDING).matrix(["b"])[0], fake_vector("b"))


def test_exact_search_sorts_by_similarity(tmp_path):
    config = EMBEDDING.model_copy(update={"dimensions": 2})
    file = VectorFile(tmp_path, config)
    chunks = [chunking.LocalChunk(text, decision_id=i) for i, text in enumerate("abcd")]
    file.add("abcd", [[0, 1], [3, 3], [5, 0], [1, 1]])  # the length does not matter
    nearest = chunking.ExactSearch(chunks, file).nearest(np.array([1.0, 0.0]))
    assert [chunk.text for chunk in nearest] == ["c", "b", "d", "a"]
    assert len(chunking.ExactSearch(chunks, file).nearest(np.array([1.0, 0.0]), 2)) == 2


def test_strict_needs_the_version_and_any_version_does_not():
    old, new = (Version("F1_REGULATIONS", "B1.1", date(2026, month, 1)) for month in (1, 6))
    question = GoldenQuestion(8, DAY, "Speeding.", (new,))
    ranking = [Retrieved(frozenset([1]), 500), Retrieved(frozenset([1, 2]), 1600)]
    values = score_golden(question, ranking, {1: old, 2: new}, CONFIG).values
    assert (values["strict_mrr_at_10"], values["any_version_mrr_at_10"]) == (0.5, 1)
    assert values["strict_recall_in_2000_tokens"] == 0  # the second one does not fit
    assert values["any_version_recall_in_2000_tokens"] == 1


def test_the_source_of_a_precedent_is_removed():
    question = PrecedentQuestion(8, DAY, "Speeding.", (("ISC", "Article 1"),), (9,))
    ranking = [Retrieved(frozenset([i]), 100) for i in (8, 7, 7, 9)]
    scored = score_precedents(question, ranking, CONFIG)
    assert scored.values["mrr_at_10"] == 0.5
    assert scored.results == ((7,), (9,))
    assert (scored.season, scored.articles) == (2026, (("ISC", "Article 1"),))


def _scored(season, article, value, metric="m"):
    return Scored(1, season, ((article, "1"),), {metric: value})


def test_both_averages_and_the_seasons():
    rows = [_scored(2025, "A", 1), _scored(2025, "A", 1), _scored(2026, "B", 0)]
    summary = summarise(rows)
    assert summary.per_question["m"].value == pytest.approx(2 / 3)
    assert summary.per_article["m"].value == 0.5
    assert {s: v.per_question["m"].value for s, v in by_season(rows).items()} == {2025: 1, 2026: 0}


def test_the_best_fixed_and_a_tie():
    metric = "strict_recall_in_2000_tokens"

    def results(first, second):
        values = zip(chunking.FIXED, (first, second), strict=True)
        return {name: {GOLDEN: [_scored(2026, "A", value, metric)]} for name, value in values}

    assert best_fixed(results(0.4, 0.5), CONFIG) == "fixed_overlap"
    assert best_fixed(results(0.5, 0.5), CONFIG) == "fixed"


def test_without_yes_nothing_is_embedded(material, tmp_path, capsys):
    def client():
        raise AssertionError("the paid API was called")

    assert run_chunking(material, CONFIG, INDEX, client, yes=False, directory=tmp_path) == 0
    output = capsys.readouterr().out
    assert "USD" in output
    assert "--yes" in output
    assert not (tmp_path / "results").exists()


def test_the_whole_comparison(material, tmp_path, capsys):
    client, logged = FakeClient(), []
    run_chunking(material, CONFIG, INDEX, lambda: client, True, tmp_path, logged.extend)
    assert len(logged) == 8  # four variants and two sets
    assert "Speeding" not in repr(logged)  # what goes to MLflow has no text either
    assert "Pit lane" not in repr(logged)
    content = json.loads((tmp_path / "results" / "chunking.json").read_text())
    assert set(content["variants"]) == set(chunking.VARIANTS)
    fixed = content["variants"]["fixed"]
    assert fixed["chunks"] == 3
    summary = fixed["sets"][GOLDEN]["summary"]
    assert summary["per_question"]["strict_recall_at_10"]["value"] == 1
    # by id, without the text of any document
    assert "Speeding" not in json.dumps(content)
    assert "Pit lane" not in json.dumps(content)
    # a second run has nothing to pay for, so it does not need --yes
    calls = len(client.calls)
    run_chunking(material, CONFIG, INDEX, lambda: client, yes=False, directory=tmp_path)
    assert len(client.calls) == calls
    assert "best fixed" in capsys.readouterr().out
