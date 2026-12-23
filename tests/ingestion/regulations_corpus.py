"""Access to the fixture set of the regulations (spec 03, step 6), one PDF per format.

`regulations_corpus.json` was written by reading the pages, not from the output of a parser. For
each PDF it names some articles: reference, parent, title and, for a few, the hash of the text.
The texts themselves are never committed. A test that needs a PDF is skipped when it is not in
`data/raw/regulations/`.

What an article's text is, and therefore what is hashed (`text_sha256`):
- its own text only, without its number or letter, its title or the text of its children. Text
  that goes on after a list of children belongs to the parent and follows it (`34.9` of 2025);
- without struck-out text, page headers or the French column;
- the title itself, for an article that has nothing else;
- for a section of the driving standards, everything below its title, list markers included.
A title has no final colon. `all_refs`, when present, is every reference of the document.
"""

import json
from pathlib import Path

import pytest

from src.common.config import ROOT
from src.ingestion.regulation_sources import Issue, issue_path, load_sources

FIXTURES = json.loads((Path(__file__).parent / "regulations_corpus.json").read_text("utf-8"))


def by_id(fixture_id: str) -> dict:
    return next(f for f in FIXTURES if f["id"] == fixture_id)


def fixture_path(fixture: dict) -> Path:
    issue = Issue(
        fixture["code"], fixture["section"], fixture["season"], fixture["id"], fixture["file"]
    )
    return issue_path(ROOT / load_sources().cache_dir, issue)


def fixture_bytes(fixture_id: str) -> bytes:
    """The PDF of a fixture from the local cache, or skip the test."""
    path = fixture_path(by_id(fixture_id))
    if not path.is_file():
        pytest.skip(f"{path.name} not in the local cache")
    return path.read_bytes()
