from dataclasses import asdict

import pytest

from src.ingestion.parsers.decision import parse_decision
from src.ingestion.penalties import Penalty, parse_penalty
from tests.ingestion.corpus import FIXTURES, fixture_text, ids


@pytest.mark.parametrize(
    ("decision", "kind", "value"),
    [  # one row of the spec's table each
        ("5 second time penalty", "time_penalty", 5),
        ("10 seconds added to the elapsed time", "time_penalty", 10),
        ("Drive through penalty", "drive_through", None),
        ("10 second stop and go penalty", "stop_and_go", 10),
        ("3 grid place drop", "grid_drop", 3),
        ("Drop of 5 grid positions for the next Race", "grid_drop", 5),
        ("Required to start the Race from the pit lane.", "pit_lane_start", None),
        ("Car 11 is required to start the Race from pit lane.", "pit_lane_start", None),
        ("Fine of €5,000", "fine", 5000),
        ("EUR 25,000 of which EUR 12,500 is suspended", "fine", 25000),
        ("Reprimand", "reprimand", None),
        ("Reprimand (driving)", "reprimand", None),
        ("Warning", "warning", None),
        ("Black and white flag", "warning", None),
        ("Disqualified", "disqualification", None),
        ("Disqualification from qualifying", "disqualification", None),
        ("Lap time deleted", "lap_time_deleted", None),
        ("Deletion of lap time", "lap_time_deleted", None),
        (
            "The lap time set by the cars that went through the double waved yellow flag zone "
            "will be cancelled",
            "lap_time_deleted",
            None,
        ),
        ("No further action", "no_further_action", None),
    ],
)
def test_wording_to_penalty(decision, kind, value):
    penalty = parse_penalty(decision)
    assert (penalty.type, penalty.value) == (kind, value)


def test_the_most_severe_penalty_is_the_main_one():
    text = "Drop of 3 grid positions and the competitor is fined €10,000."
    assert parse_penalty(text).type == "grid_drop"
    assert parse_penalty("10 second stop and go penalty").type == "stop_and_go"


def test_points_in_any_position_and_suspended_parts():
    assert parse_penalty("2 penalty points (total of 3). 5 second time penalty.").points == 2
    assert parse_penalty("Fine of €5,000 – Suspended until the end of 2023").suspended is True


def test_a_licence_suspension_is_not_a_suspended_penalty_and_removes_no_points():
    text = (
        "The Super Licence of the driver of Car 20 is suspended for the next Competition. "
        "Following this suspension, 12 penalty points will be removed."
    )
    assert parse_penalty(text) == Penalty("other", None, None, False)


def test_wording_that_matches_nothing_is_other():
    assert parse_penalty("The result of the session stands.").type == "other"
    withdrawal = "This request is approved. The grid positions will be determined in accordance"
    assert parse_penalty(withdrawal).type == "other"  # not a grid drop


DECISIONS = [f for f in FIXTURES if f["status"] == "published" and f["expected"]["decision"]]


@pytest.mark.parametrize("fixture", DECISIONS, ids=ids(DECISIONS))
def test_penalty_of_every_fixture_decision(fixture):
    parsed = parse_decision(fixture_text(fixture["id"]).norm)
    assert (
        asdict(parse_penalty(parsed.get("decision"))) == fixture["expected"]["decision"]["penalty"]
    )


def test_the_lap_time_of_a_car_deleted():  # Bahrain 2025 doc 31: a lap time has a full stop
    decision = "The lap time of 1:31.998 of Car 27 recorded in Q1 is deleted."
    assert parse_penalty(decision).type == "lap_time_deleted"
