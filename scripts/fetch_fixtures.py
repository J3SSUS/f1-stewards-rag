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
import re
import sys
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote, urlparse

from pydantic import BaseModel

from src.common.config import CONFIG_DIR, ROOT, load_json_config

CORPUS = ROOT / "tests" / "ingestion" / "corpus.json"
URLS = ROOT / "tests" / "ingestion" / "corpus_urls.local.json"


class IngestionConfig(BaseModel):
    delay_seconds: float
    user_agent: str
    seasons: list[int]
    cache_dir: str


class Fixture(BaseModel):
    """The identity of a fixture document. The expected values are read by the corpus tests."""

    id: str
    season: int
    event: str
    title: str
    status: str = "published"  # published | recalled


def event_slug(event: str) -> str:
    """`2023 Austrian Grand Prix` -> `austrian-grand-prix`; accents and the season removed."""
    text = unicodedata.normalize("NFKD", event).encode("ascii", "ignore").decode()
    text = re.sub(r"^\d{4}\s+", "", text.strip().lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def cache_path(cache_dir: Path, season: int, event: str, url: str) -> Path:
    """Where the file of `url` is kept: the original file name, under season and event."""
    name = unquote(Path(urlparse(url).path).name)
    if not name or "/" in name or name.startswith("."):
        raise ValueError(f"Cannot take a file name from {url}")
    return cache_dir / str(season) / event_slug(event) / name


class Throttle:
    """Makes every call to `wait` return at least `delay` seconds after the previous one."""

    def __init__(
        self,
        delay: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.delay, self.clock, self.sleep = delay, clock, sleep
        self.last: float | None = None

    def wait(self) -> None:
        if self.last is not None:
            remaining = self.delay - (self.clock() - self.last)
            if remaining > 0:
                self.sleep(remaining)
        self.last = self.clock()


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

    config = load_json_config("ingestion", IngestionConfig, CONFIG_DIR)
    cache_dir = ROOT / config.cache_dir
    fixtures = [f for f in load_fixtures() if f.status == "published"]
    urls = load_urls()

    missing = [f.id for f in fixtures if f.id not in urls]
    if missing:
        print(f"No URL for: {', '.join(missing)}", file=sys.stderr)
        return 1

    pending = []
    for fixture in fixtures:
        path = cache_path(cache_dir, fixture.season, fixture.event, urls[fixture.id])
        if not path.is_file():
            pending.append((fixture, path))
    print(f"{len(fixtures) - len(pending)} cached, {len(pending)} to download")
    if args.dry_run or not pending:
        for fixture, path in pending:
            print(f"  {fixture.id} -> {path.relative_to(ROOT)}")
        return 0

    import httpx  # only when downloading
    import truststore

    truststore.inject_into_ssl()
    throttle, failed = Throttle(config.delay_seconds), 0
    headers = {"User-Agent": config.user_agent}
    with httpx.Client(headers=headers, timeout=30, follow_redirects=True) as client:
        for fixture, path in pending:
            throttle.wait()
            try:
                response = client.get(urls[fixture.id])
                response.raise_for_status()
                if "pdf" not in response.headers.get("content-type", ""):
                    raise ValueError(f"not a PDF: {response.headers.get('content-type')}")
            except (httpx.HTTPError, ValueError) as error:
                failed += 1
                print(f"FAIL {fixture.id}: {error}", file=sys.stderr)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(path.suffix + ".part")
            partial.write_bytes(response.content)
            partial.replace(path)
            print(f"OK   {fixture.id}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
