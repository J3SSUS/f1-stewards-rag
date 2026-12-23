"""The fixture set itself: a mistake in it would look like a mistake of a parser."""

import re

import pytest

from src.common.refs import CODES, canonical
from tests.ingestion.regulations_corpus import FIXTURES, by_id, fixture_bytes

IDS = [f["id"] for f in FIXTURES]


def hashes(fixture_id):
    return {a["ref"]: a.get("text_sha256") for a in by_id(fixture_id)["articles"]}


def test_there_is_one_fixture_per_format():
    assert len(FIXTURES) == len(set(IDS)) == 14
    assert {f["code"] for f in FIXTURES} == set(CODES)


@pytest.mark.parametrize("fixture", FIXTURES, ids=IDS)
def test_references_are_canonical_and_hang_from_their_parent(fixture):
    refs = [a["ref"] for a in fixture["articles"]]
    assert len(refs) == len(set(refs))
    for article in fixture["articles"]:
        ref, parent = article["ref"], article["parent_ref"]
        assert canonical(fixture["code"], ref) == ref
        if parent:
            assert canonical(fixture["code"], parent) == parent
            assert ref.startswith(parent) and ref != parent
        assert re.fullmatch(r"[0-9a-f]{64}", article.get("text_sha256", "0" * 64))
    assert set(refs) <= set(fixture.get("all_refs", refs))


@pytest.mark.parametrize("fixture_id", IDS)
def test_the_cached_file_is_a_pdf(fixture_id):
    assert fixture_bytes(fixture_id).startswith(b"%PDF")


def test_what_the_corpus_says_about_versions():
    """The changes between two issues that the spec relies on."""
    old, new = hashes("section-b-2026-08"), hashes("section-b-2026-09")
    assert old["B1.6.2a"] != new["B1.6.2a"] and old["B1.6.2b"] == new["B1.6.2b"]
    old, new = hashes("appendix-l-2022"), hashes("appendix-l-2024")
    conduct = "Appendix L, Chapter IV, Article 2"
    assert old[f"{conduct} c)"] != new[f"{conduct} c)"]
    assert old[f"{conduct} d)"] == new[f"{conduct} d)"]
    old, new = hashes("isc-2022"), hashes("isc-2026-06")
    assert old["Article 12.2.1 i)"] == new["Article 12.2.1 i)"]
