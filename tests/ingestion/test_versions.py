"""Article versions over the issues of one code and section, without a database."""

import random
from dataclasses import replace
from itertools import count

import pytest

from src.ingestion.parsers.regulation import Article
from src.ingestion.versions import Changes, Version, compare, text_sha256


def articles(**texts):
    return [Article(ref, None, None, text, 1) for ref, text in texts.items()]


def apply(stored: list[Version], changes: Changes, ids) -> list[Version]:
    """What the store does with the changes."""
    gone = {v.article_id for v in [*changes.delete, *changes.update]}
    kept = [v for v in stored if v.article_id not in gone]
    return kept + changes.update + [replace(v, article_id=next(ids)) for v in changes.insert]


def load(*issues, order=None):
    stored, ids = [], count(1)
    for position in order or range(len(issues)):
        stored = apply(stored, compare(stored, position, articles(**issues[position])), ids)
    return stored


def ranges(stored):
    return sorted((v.ref, v.text, v.first, v.last) for v in stored)


def test_unchanged_changed_new_and_removed():
    issues = [{"A1": "x", "A2": "x", "A3": "x"}, {"A1": "x", "A2": "y", "A4": "x"}]
    assert ranges(load(*issues)) == [
        ("A1", "x", 0, 1),
        ("A2", "x", 0, 0),
        ("A2", "y", 1, 1),
        ("A3", "x", 0, 0),
        ("A4", "x", 1, 1),
    ]
    changes = compare(load(issues[0]), 1, articles(**issues[1]))
    assert (changes.new, changes.changed, changes.removed) == (["A4"], ["A2"], ["A3"])


def test_an_article_that_comes_back_has_two_versions():
    assert ranges(load({"A1": "x"}, {}, {"A1": "x"})) == [("A1", "x", 0, 0), ("A1", "x", 2, 2)]
    assert len(load({"A1": "x"}, {"A1": "y"}, {"A1": "x"})) == 3


def test_a_space_or_a_line_break_is_not_a_version():
    assert text_sha256("a  b\nc (1)") == text_sha256("a b c ( 1)") != text_sha256("a b d (1)")
    assert ranges(load({"A1": "a b"}, {"A1": "a\nb"})) == [("A1", "a b", 0, 1)]


def test_a_version_has_the_title_and_parent_of_its_first_issue():
    stored = [Version("A1", None, "Old", "x", 0, 1, article_id=7)]
    new = [Article("A1", "A", "New", "x", 1)]
    assert compare(stored, 1, new) == Changes()
    assert compare(stored, 0, new).update == [replace(stored[0], parent_ref="A", title="New")]


def test_a_parser_fix_joins_two_versions_and_keeps_the_first_id():
    stored = load({"A1": "x"}, {"A1": "x noise"}, {"A1": "x"})
    changes = compare(stored, 1, articles(A1="x"))
    assert [(v.article_id, v.first, v.last) for v in changes.update] == [(1, 0, 2)]
    assert [v.article_id for v in changes.delete] == [2, 3] and not changes.insert


def test_a_repeated_article_is_an_error():
    with pytest.raises(ValueError, match="A1"):
        compare([], 0, articles(A1="x") * 2)


def test_any_order_gives_the_same_versions_and_a_second_load_changes_nothing():
    rng = random.Random(3)
    for _ in range(300):
        issues = [
            {ref: rng.choice("xy") for ref in ("A1", "A2") if rng.random() < 0.8} for _ in range(5)
        ]
        expected = []
        for ref in ("A1", "A2"):
            for i, issue in enumerate(issues):
                if ref not in issue:
                    continue
                if i and issues[i - 1].get(ref) == issue[ref]:
                    expected[-1][3] = i
                else:
                    expected.append([ref, issue[ref], i, i])
        # an issue loaded wrongly first, then every issue in any order, as after a parser fix
        order = rng.sample(range(5), 5)
        stored, ids = [], count(1)
        for position in order:
            wrong = articles(A1=rng.choice("xy"), A2="z")
            stored = apply(stored, compare(stored, position, wrong), ids)
        for position in order:
            stored = apply(stored, compare(stored, position, articles(**issues[position])), ids)
        assert ranges(stored) == sorted(map(tuple, expected))
        for position in range(5):
            again = compare(stored, position, articles(**issues[position]))
            assert not (again.delete or again.update or again.insert)
