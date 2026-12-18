"""Access to the fixture set for the corpus tests. A test that needs a PDF is skipped when the PDF
is not in the local cache (it is never committed): run `scripts.fetch_fixtures` to get them."""

import json
from functools import cache
from pathlib import Path

import pytest

from src.common.config import ROOT
from src.ingestion.fetch import cache_path, load_config
from src.ingestion.text import DocumentText, pdf_text

HERE = Path(__file__).parent
FIXTURES = json.loads((HERE / "corpus.json").read_text("utf-8"))
URLS = HERE / "corpus_urls.local.json"


def by_id(fixture_id: str) -> dict:
    return next(f for f in FIXTURES if f["id"] == fixture_id)


@cache
def _urls() -> dict:
    return json.loads(URLS.read_text("utf-8")) if URLS.is_file() else {}


@cache
def fixture_text(fixture_id: str) -> DocumentText:
    """The text of a fixture PDF from the local cache, or skip the test."""
    fixture = by_id(fixture_id)
    url = _urls().get(fixture_id)
    if not url:
        pytest.skip("fixture URLs not available (corpus_urls.local.json)")
    path = cache_path(ROOT / load_config().cache_dir, fixture["season"], fixture["event"], url)
    if not path.is_file():
        pytest.skip(f"{path.name} not in the local cache")
    return pdf_text(path.read_bytes())


def ids(fixtures) -> list[str]:
    return [f["id"] for f in fixtures]
