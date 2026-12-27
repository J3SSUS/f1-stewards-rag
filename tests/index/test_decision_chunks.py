from decimal import Decimal

import pytest

from src.index.chunker import decision_text
from src.index.headers import PENALTY_NAMES, Decision, decision_header
from src.ingestion.penalties import SEVERITY


def _decision(**changes):
    values = {
        "decision_id": 1,
        "season": 2023,
        "event": "Austrian Grand Prix",
        "session": "Race",
        "fact": "Unsafe release of car 31.",
        "reason": "The car was released into the path of another car.",
        "decision": "5 second time penalty.",
        "penalty_type": "time_penalty",
        "penalty_value": Decimal("5"),
        "penalty_points": None,
        "penalty_suspended": False,
        "outcome_status": "in_force",
    }
    return Decision(**values | changes)


def _penalty_line(**changes):
    lines = decision_header(_decision(**changes)).split("\n")
    return next((line for line in lines if line.startswith("Penalty: ")), None)


def test_the_header_of_the_spec():
    assert decision_header(_decision()) == (
        "Stewards' decision, Austrian Grand Prix 2023, Race\n"
        "Penalty: 5 second time penalty\n"
        "Outcome: in force"
    )


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        ("time_penalty", "10", "10 second time penalty"),
        ("time_penalty", None, "time penalty"),
        ("drive_through", None, "drive-through penalty"),
        ("stop_and_go", "10", "10 second stop-and-go penalty"),
        ("stop_and_go", None, "stop-and-go penalty"),
        ("grid_drop", "3", "3 place grid drop"),
        ("grid_drop", None, "grid drop"),
        ("pit_lane_start", None, "pit lane start"),
        ("fine", "100", "100 euro fine"),
        ("fine", "500000", "500,000 euro fine"),
        ("reprimand", None, "reprimand"),
        ("warning", None, "warning"),
        ("disqualification", None, "disqualification"),
        ("lap_time_deleted", None, "lap time deleted"),
        ("no_further_action", None, "no further action"),
    ],
)
def test_the_penalty_of_each_type(kind, value, expected):
    value = Decimal(value) if value else None
    assert _penalty_line(penalty_type=kind, penalty_value=value) == f"Penalty: {expected}"


def test_a_penalty_of_type_other_has_no_line():
    assert _penalty_line(penalty_type="other", penalty_value=None) is None


def test_every_penalty_type_has_a_name():
    assert set(PENALTY_NAMES) == set(SEVERITY)


def test_a_suspended_penalty():
    line = _penalty_line(
        penalty_type="fine", penalty_value=Decimal("30000"), penalty_suspended=True
    )
    assert line == "Penalty: 30,000 euro fine, suspended in full or in part"


@pytest.mark.parametrize(("points", "expected"), [(1, "1 penalty point"), (2, "2 penalty points")])
def test_penalty_points(points, expected):
    assert _penalty_line(penalty_points=points) == f"Penalty: 5 second time penalty, {expected}"


@pytest.mark.parametrize("status", ["rescinded", "amended"])
def test_the_outcome_is_named(status):
    header = decision_header(_decision(outcome_status=status))
    assert header.endswith(f"\nOutcome: {status}")


def test_without_a_session():
    header = decision_header(_decision(session=None))
    assert header.startswith("Stewards' decision, Austrian Grand Prix 2023\n")


@pytest.mark.parametrize(
    ("missing", "expected"),
    [
        ((), "Unsafe release of car 31.\nThe car was released into the path of another car."),
        (("reason",), "Unsafe release of car 31.\n5 second time penalty."),
        (("fact",), "The car was released into the path of another car."),
        (("fact", "reason"), "5 second time penalty."),
    ],
)
def test_the_text_of_a_decision(missing, expected):
    assert decision_text(_decision(**dict.fromkeys(missing))) == expected
