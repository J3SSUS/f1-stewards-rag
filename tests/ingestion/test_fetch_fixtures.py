from pathlib import Path

import pytest

from scripts.fetch_fixtures import Throttle, cache_path, event_slug


def test_event_slug_drops_season_and_accents():
    assert event_slug("2026 São Paulo Grand Prix") == "sao-paulo-grand-prix"
    assert event_slug("2023 Austrian Grand Prix") == "austrian-grand-prix"


def test_cache_path_keeps_the_original_file_name():
    url = (
        "https://www.fia.com/sites/default/files/decision-document/"
        "2022%20Abu%20Dhabi%20Grand%20Prix%20-%20Offence%20-%20Car%2063.pdf"
    )
    path = cache_path(Path("cache"), 2022, "2022 Abu Dhabi Grand Prix", url)
    assert path == Path(
        "cache/2022/abu-dhabi-grand-prix/2022 Abu Dhabi Grand Prix - Offence - Car 63.pdf"
    )


def test_cache_path_refuses_a_url_without_file_name():
    with pytest.raises(ValueError):
        cache_path(Path("cache"), 2022, "x", "https://www.fia.com/")


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def test_throttle_keeps_ten_seconds_between_requests():
    clock = FakeClock()
    throttle = Throttle(10, clock=clock, sleep=clock.sleep)
    starts = []
    for work in (0, 3, 12):
        throttle.wait()
        starts.append(clock.now)
        clock.now += work
    assert clock.sleeps[0] == 10  # the second request waited the full delay
    assert all(b - a >= 10 for a, b in zip(starts, starts[1:], strict=False))
