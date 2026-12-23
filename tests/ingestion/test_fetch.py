"""The fetcher, with a fake transport and a fake clock: no test touches the network."""

from pathlib import Path

import httpx
import pytest

from src.ingestion.fetch import (
    Fetcher,
    IngestionConfig,
    NotAPdf,
    Throttle,
    absolute_url,
    cache_path,
    event_slug,
)

CONFIG = IngestionConfig(
    delay_seconds=10, user_agent="test-agent/1.0", seasons=[2026], cache_dir="cache"
)
PDF_URL = "https://www.fia.com/system/files/decision-document/doc_80.pdf"


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def fetcher(tmp_path, handler, clock=None):
    clock = clock or FakeClock()
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Fetcher(CONFIG, client, Throttle(10, clock, clock.sleep), root=tmp_path), clock


def pdf_handler(seen):
    def handle(request):
        seen.append(request)
        return httpx.Response(
            200, content=b"%PDF-1.7 x", headers={"content-type": "application/pdf"}
        )

    return handle


def test_event_slug_drops_season_and_accents():
    assert event_slug("2026 São Paulo Grand Prix") == "sao-paulo-grand-prix"
    assert event_slug("United States Grand Prix - Right of Review") == (
        "united-states-grand-prix-right-of-review"
    )


def test_cache_path_keeps_the_original_file_name():
    url = absolute_url(
        "/sites/default/files/decision-document/2022 Abu Dhabi - Offence - Car 63.pdf"
    )
    path = cache_path(Path("cache"), 2022, "Abu Dhabi Grand Prix", url)
    assert path == Path("cache/2022/abu-dhabi-grand-prix/2022 Abu Dhabi - Offence - Car 63.pdf")


def test_cache_path_refuses_a_url_without_file_name():
    with pytest.raises(ValueError):
        cache_path(Path("cache"), 2022, "x", "https://www.fia.com/")


def test_links_are_encoded_once():
    raw = "/sites/default/files/decision-document/2022 Abu Dhabi - Doc.pdf"
    encoded = (
        "https://www.fia.com/sites/default/files/decision-document/2022%20Abu%20Dhabi%20-%20Doc.pdf"
    )
    assert absolute_url(raw) == encoded
    assert absolute_url(encoded) == encoded


def test_throttle_keeps_ten_seconds_between_requests():
    clock = FakeClock()
    throttle = Throttle(10, clock=clock, sleep=clock.sleep)
    starts = []
    for work in (0, 3, 12, 0):
        throttle.wait()
        starts.append(clock.now)
        clock.now += work
    assert all(b - a >= 10 for a, b in zip(starts, starts[1:], strict=False))
    assert clock.sleeps == [10, 7]  # nothing to wait after a 12 s download


def test_requests_carry_the_user_agent_and_are_ten_seconds_apart(tmp_path):
    seen, times = [], []
    clock = FakeClock()

    def handle(request):
        seen.append(request)
        times.append(clock.now)
        return httpx.Response(200, text="<html></html>")

    f, _ = fetcher(tmp_path, handle, clock)
    f.page("/documents/a")
    f.page("/documents/b")
    f.page("https://www.fia.com/documents/c")
    assert [str(r.url) for r in seen][0] == "https://www.fia.com/documents/a"
    assert all(r.headers["user-agent"] == "test-agent/1.0" for r in seen)
    assert all(b - a >= 10 for a, b in zip(times, times[1:], strict=False))
    assert f.requests == 3


def test_a_pdf_is_downloaded_once_then_read_from_the_cache(tmp_path):
    seen = []
    f, _ = fetcher(tmp_path, pdf_handler(seen))
    first = f.pdf(2026, "Monaco Grand Prix", PDF_URL)
    second = f.pdf(2026, "Monaco Grand Prix", PDF_URL)
    assert first.downloaded and not second.downloaded
    assert second.content == b"%PDF-1.7 x"
    assert first.path == tmp_path / "cache/2026/monaco-grand-prix/doc_80.pdf"
    assert len(seen) == 1
    assert not list(first.path.parent.glob("*.part"))


def test_an_html_answer_is_not_cached_as_a_pdf(tmp_path):
    def handle(request):
        return httpx.Response(
            200, text="<html>Just a moment</html>", headers={"content-type": "text/html"}
        )

    f, _ = fetcher(tmp_path, handle)
    with pytest.raises(NotAPdf):
        f.pdf(2026, "Monaco Grand Prix", PDF_URL)
    assert not f.cached(2026, "Monaco Grand Prix", PDF_URL).exists()


def test_an_http_error_is_raised(tmp_path):
    f, _ = fetcher(tmp_path, lambda request: httpx.Response(403))
    with pytest.raises(httpx.HTTPStatusError):
        f.page("/documents")


def test_a_pdf_can_be_kept_at_a_path_of_its_own(tmp_path):
    seen = []
    f, _ = fetcher(tmp_path, pdf_handler(seen))
    path = tmp_path / "regulations/2026/f1-regulations-b/iss_09.pdf"
    assert f.pdf_at(path, PDF_URL).downloaded and not f.pdf_at(path, PDF_URL).downloaded
    assert path.is_file() and len(seen) == 1
