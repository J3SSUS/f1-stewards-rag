from datetime import date

import pytest

from src.ingestion.events import (
    Event,
    EventAliases,
    EventMatcher,
    events_from_schedule,
    in_window,
    load_aliases,
    normalise_event_name,
)


def row(round_, name, day, fmt="conventional"):
    return {"RoundNumber": round_, "EventName": name, "EventDate": day, "EventFormat": fmt}


SCHEDULE_2026 = [
    row(0, "Pre-Season Testing", "2026-02-13", "testing"),
    row(0, "Pre-Season Testing", "2026-02-20", "testing"),
    row(6, "Monaco Grand Prix", "2026-06-07"),
    row(7, "Barcelona Grand Prix", "2026-06-14"),
    row(20, "São Paulo Grand Prix", "2026-11-08"),
]
ALIASES = EventAliases(
    aliases={
        "Barcelona-Catalunya Grand Prix": "Barcelona Grand Prix",
        "Bahrain Tests Season 2026": "Pre-Season Testing",
    },
    sponsor_words=["heineken silver", "heineken", "aramco"],
)


def test_same_schedule_gives_the_same_events():
    assert events_from_schedule(2026, SCHEDULE_2026) == events_from_schedule(2026, SCHEDULE_2026)


def test_rounds_and_race_dates():
    events = {e.name: e for e in events_from_schedule(2026, SCHEDULE_2026)}
    assert events["Monaco Grand Prix"] == Event(2026, "Monaco Grand Prix", 6, date(2026, 6, 7))


def test_repeated_tests_get_their_date_and_no_round():
    tests = [e for e in events_from_schedule(2026, SCHEDULE_2026) if e.round is None]
    assert [e.name for e in tests] == [
        "Pre-Season Testing (2026-02-13)",
        "Pre-Season Testing (2026-02-20)",
    ]
    assert {e.base_name for e in tests} == {"Pre-Season Testing"}


def test_a_single_test_keeps_its_name():
    events = events_from_schedule(2025, [row(0, "Pre-Season Testing", "2025-02-28", "testing")])
    assert events[0].name == "Pre-Season Testing" and events[0].round is None


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("2023 SÃO PAULO GRAND PRIX", "sao paulo"),
        ("São Paulo Grand Prix", "sao paulo"),
        ("Formula 1 Heineken Silver Las Vegas Grand Prix 2026", "las vegas 2026"),
        ("FORMULA 1 ARAMCO GRAN PREMIO", "gran premio"),
        ("Pre-Season Testing (2026-02-13)", "pre season testing"),
    ],
)
def test_normalised_names(name, key):
    assert normalise_event_name(name, ALIASES.sponsor_words) == key


def test_accents_case_and_sponsors_match():
    matcher = EventMatcher(events_from_schedule(2026, SCHEDULE_2026), ALIASES)
    assert matcher.match(2026, "2026 SÃO PAULO GRAND PRIX").name == "São Paulo Grand Prix"
    assert matcher.match(2026, "Formula 1 Heineken Monaco Grand Prix").name == "Monaco Grand Prix"
    assert matcher.unmatched == []


def test_alias_is_used_when_the_name_does_not_match():
    matcher = EventMatcher(events_from_schedule(2026, SCHEDULE_2026), ALIASES)
    assert matcher.match(2026, "Barcelona-Catalunya Grand Prix").name == "Barcelona Grand Prix"


def test_an_unmatched_name_is_reported_not_guessed():
    matcher = EventMatcher(events_from_schedule(2026, SCHEDULE_2026), ALIASES)
    assert matcher.match(2026, "Portuguese Grand Prix") is None
    assert matcher.match(2025, "Monaco Grand Prix") is None  # another season
    matcher.match(2026, "Portuguese Grand Prix")
    assert matcher.unmatched == [(2026, "Portuguese Grand Prix"), (2025, "Monaco Grand Prix")]


def test_repeated_tests_match_the_nearest_date_or_are_reported():
    matcher = EventMatcher(events_from_schedule(2026, SCHEDULE_2026), ALIASES)
    near = matcher.match(2026, "Bahrain Tests Season 2026", near=date(2026, 2, 19))
    assert near.name == "Pre-Season Testing (2026-02-20)"
    assert matcher.match(2026, "Bahrain Tests Season 2026") is None
    assert matcher.unmatched == [(2026, "Bahrain Tests Season 2026")]


def test_window_selects_by_event_date():
    events = events_from_schedule(2026, SCHEDULE_2026)
    names = [e.name for e in in_window(events, date(2026, 6, 1), date(2026, 6, 14))]
    assert names == ["Monaco Grand Prix", "Barcelona Grand Prix"]


def test_the_committed_aliases_load():
    aliases = load_aliases()
    assert aliases.aliases["Brazilian Grand Prix"] == "São Paulo Grand Prix"
