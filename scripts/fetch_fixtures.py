"""Download the documents of the fixture set into the local cache.

    uv run python -m scripts.fetch_fixtures [--dry-run]

The committed list `tests/ingestion/corpus.json` names each document by season, event and title,
never by URL. The URLs live in `tests/ingestion/corpus_urls.local.json` (gitignored), a map from
fixture id to URL, so the repository holds no links to the FIA files (spec 02).

Files go to `data/raw/stewards/<season>/<event-slug>/<original file name>`. A cached file is not
downloaded again, and two requests to fia.com are never less than `delay_seconds` apart
(`robots.txt` asks for 10 s).
"""

import argparse
import json
import sys
from pathlib import Path

import httpx
from pydantic import BaseModel

from src.common.config import ROOT
from src.ingestion.fetch import Fetcher, NotAPdf, load_config

CORPUS = ROOT / "tests" / "ingestion" / "corpus.json"
URLS = ROOT / "tests" / "ingestion" / "corpus_urls.local.json"


class Fixture(BaseModel):
    """The identity of a fixture document. The expected values are read by the corpus tests."""

    id: str
    season: int
    event: str
    title: str
    status: str = "published"  # published | recalled


def load_fixtures(path: Path = CORPUS) -> list[Fixture]:
    return [Fixture.model_validate(item) for item in json.loads(path.read_text("utf-8"))]


def load_urls(path: Path = URLS) -> dict[str, str]:
    if not path.is_file():
        raise SystemExit(f"Missing {path.relative_to(ROOT)}: a JSON map from fixture id to URL.")
    return json.loads(path.read_text("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="list what would be downloaded")
    args = parser.parse_args(argv)

    fixtures = [f for f in load_fixtures() if f.status == "published"]
    urls = load_urls()
    missing = [f.id for f in fixtures if f.id not in urls]
    if missing:
        print(f"No URL for: {', '.join(missing)}", file=sys.stderr)
        return 1

    config = load_config()
    if args.dry_run:
        from src.ingestion.fetch import cache_path

        cache_dir = ROOT / config.cache_dir
        pending = [
            f
            for f in fixtures
            if not cache_path(cache_dir, f.season, f.event, urls[f.id]).is_file()
        ]
        print(f"{len(fixtures) - len(pending)} cached, {len(pending)} to download")
        for fixture in pending:
            print(f"  {fixture.id}")
        return 0

    fetcher, failed = Fetcher(config), 0
    for fixture in fixtures:
        try:
            pdf = fetcher.pdf(fixture.season, fixture.event, urls[fixture.id])
        except (httpx.HTTPError, NotAPdf) as error:
            failed += 1
            print(f"FAIL {fixture.id}: {error}", file=sys.stderr)
            continue
        if pdf.downloaded:
            print(f"OK   {fixture.id}")
    print(f"{fetcher.requests} requests, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
