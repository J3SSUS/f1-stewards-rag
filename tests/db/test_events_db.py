"""Events in the database: loading the same calendar twice changes nothing."""

from datetime import date

from src.ingestion.events import Event, load_events, store_events

EVENTS = [
    Event(2026, "Monaco Grand Prix", 6, date(2026, 6, 7)),
    Event(2026, "Pre-Season Testing (2026-02-13)", None, date(2026, 2, 13), "Pre-Season Testing"),
    Event(2026, "Pre-Season Testing (2026-02-20)", None, date(2026, 2, 20), "Pre-Season Testing"),
]


def rows(conn):
    return conn.execute("select * from events order by event_id").fetchall()


def test_same_calendar_twice_gives_the_same_rows(schema):
    assert store_events(schema, EVENTS) == 3
    first = rows(schema)
    assert store_events(schema, EVENTS) == 0
    assert rows(schema) == first


def test_a_moved_race_updates_its_date_and_keeps_its_id(schema):
    store_events(schema, EVENTS)
    (event_id,) = schema.execute("select event_id from events where round = 6").fetchone()
    moved = [Event(2026, "Monaco Grand Prix", 6, date(2026, 6, 14))]
    assert store_events(schema, moved) == 1
    assert schema.execute("select event_id, event_date from events where round = 6").fetchone() == (
        event_id,
        date(2026, 6, 14),
    )


def test_loaded_events_keep_the_base_name_of_repeated_tests(schema):
    store_events(schema, EVENTS)
    assert {e.base_name for e in load_events(schema)} == {"Monaco Grand Prix", "Pre-Season Testing"}
