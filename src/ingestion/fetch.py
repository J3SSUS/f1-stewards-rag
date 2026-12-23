"""HTTP client for fia.com: one request every `delay_seconds`, `truststore`, a fixed user agent,
and a local cache of PDFs under `data/raw/stewards/<season>/<event-slug>/<original file name>`.
Regulations are kept under `data/raw/regulations/` (`regulation_sources.issue_path`).

Event pages are read on every run and not cached: a rerun has to see new documents. A cached PDF
is never downloaded again.
"""

import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlparse

import httpx
from pydantic import BaseModel

from src.common.config import CONFIG_DIR, ROOT, load_json_config

BASE_URL = "https://www.fia.com"


class IngestionConfig(BaseModel):
    delay_seconds: float
    user_agent: str
    seasons: list[int]
    cache_dir: str


def load_config(directory: Path = CONFIG_DIR) -> IngestionConfig:
    return load_json_config("ingestion", IngestionConfig, directory)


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


def absolute_url(href: str) -> str:
    """The URL of a link on fia.com, percent-encoded once (2022 links carry raw spaces)."""
    return urljoin(BASE_URL, quote(unquote(href), safe="/:"))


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


class NotAPdf(Exception):
    """fia.com answered with something else, such as an HTML error page."""


@dataclass
class Pdf:
    path: Path
    content: bytes
    downloaded: bool  # False when it came from the cache


class Fetcher:
    """The only way the pipeline talks to fia.com."""

    def __init__(
        self,
        config: IngestionConfig,
        client: httpx.Client | None = None,
        throttle: Throttle | None = None,
        root: Path = ROOT,
    ):
        self.cache_dir = root / config.cache_dir
        self.throttle = throttle or Throttle(config.delay_seconds)
        self.requests = 0
        if client is None:
            import truststore  # the local network intercepts TLS (DECISIONS 2026-11-13)

            truststore.inject_into_ssl()
            client = httpx.Client(timeout=30, follow_redirects=True)
        client.headers["User-Agent"] = config.user_agent
        self.client = client

    def _get(self, url: str) -> httpx.Response:
        self.throttle.wait()
        self.requests += 1
        response = self.client.get(url)
        response.raise_for_status()
        return response

    def page(self, path_or_url: str) -> str:
        """The HTML of a page of fia.com, always from the network."""
        return self._get(urljoin(BASE_URL, path_or_url)).text

    def cached(self, season: int, event: str, url: str) -> Path:
        return cache_path(self.cache_dir, season, event, url)

    def pdf(self, season: int, event: str, url: str) -> Pdf:
        """The PDF of `url`, from the cache when it is there."""
        return self.pdf_at(self.cached(season, event, url), url)

    def pdf_at(self, path: Path, url: str) -> Pdf:
        """The PDF of `url`, kept at `path`: regulations have a cache of their own (spec 03)."""
        if path.is_file():
            return Pdf(path, path.read_bytes(), downloaded=False)
        response = self._get(url)
        content_type = response.headers.get("content-type", "")
        if "pdf" not in content_type and not response.content.startswith(b"%PDF"):
            raise NotAPdf(f"{url}: {content_type or 'no content type'}")
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(path.suffix + ".part")
        partial.write_bytes(response.content)
        partial.replace(path)  # an interrupted download never looks like a cached file
        return Pdf(path, response.content, downloaded=True)
