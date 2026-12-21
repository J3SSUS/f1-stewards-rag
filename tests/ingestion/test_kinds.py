import json
from pathlib import Path

import pytest

from src.ingestion.kinds import (
    NEITHER,
    NOT_STEWARDS,
    STEWARDS,
    classify,
    has_decision_template,
    kind_from_text,
    kind_from_title,
    strip_prefix,
    title_bucket,
)
from src.ingestion.text import normalise
from tests.ingestion.corpus import FIXTURES, fixture_text, ids

HERE = Path(__file__).parent
PAGE_TITLES = [
    (path.stem, item["title"], item["bucket"])
    for path in sorted((HERE / "event_titles").glob("*.json"))
    for item in json.loads(path.read_text("utf-8"))["titles"]
    if item["bucket"] != "recalled"
]


# --- text ----------------------------------------------------------------------------------------


def test_normalise_replaces_non_breaking_spaces_and_ligatures():
    assert normalise("No / Driver\xa012\xa0-\xa0Kimi") == "No / Driver 12 - Kimi"
    assert normalise("Speciﬁc oﬃcials") == "Specific officials"


# --- title buckets -------------------------------------------------------------------------------


@pytest.mark.parametrize(("page", "title", "bucket"), PAGE_TITLES, ids=lambda v: str(v)[:50])
def test_title_buckets_of_real_event_pages(page, title, bucket):
    assert title_bucket(title) == bucket


@pytest.mark.parametrize(
    ("title", "bucket"),
    [
        ("Doc 73 - Infringement - Car 10 - Pit lane speeding", STEWARDS),
        ("Doc 42 - Infringment - Car 77 - Pit Lane Speeding", STEWARDS),  # typo on fia.com
        ("Race Deleted Lap Times", STEWARDS),
        ("DOC 104 - Mercedes - Withdrawal Right of Review", STEWARDS),
        ("Information - Aston Martin Protest", STEWARDS),
        ("Doc 86 - Infringement - Car 11 - Failing to follow Race Directors Event Notes", STEWARDS),
        ("Final Race Classification", NOT_STEWARDS),
        ("Doc 9 - Timetable V3", NOT_STEWARDS),
        ("Entry List", NOT_STEWARDS),
        ("Doc 65 - Pre-Race Procedure", NOT_STEWARDS),
        ("Doc 41 - Car 01; CDS not functioning when car stopped on the track", NEITHER),
        ("Gearbox Issue", NEITHER),
    ],
)
def test_title_buckets(title, bucket):
    assert title_bucket(title) == bucket


def test_prefixes_are_removed_before_classifying():
    assert strip_prefix("Recalled - DOC 103 - Mercedes - Withdrawal") == "Mercedes - Withdrawal"
    assert strip_prefix("Recalled DOC 21 - Summons") == "Summons"
    assert strip_prefix("Doc 60 -Infringement") == "Infringement"


@pytest.mark.parametrize(
    "fixture", [f for f in FIXTURES if f["status"] == "published"], ids=lambda f: f["id"]
)
def test_no_stewards_document_of_the_fixture_set_is_skipped(fixture):
    assert title_bucket(fixture["title"]) != NOT_STEWARDS


# --- kinds ---------------------------------------------------------------------------------------

TEMPLATE = """The Stewards, having received a report from the Race Director, have considered the
following matter and determine the following:
No / Driver 4 - A Driver
Decision 5 second time penalty.
"""


def test_the_decision_template():
    assert has_decision_template(TEMPLATE)
    assert not has_decision_template("determine the following:\nDecision 1: admissible.")
    assert kind_from_text(TEMPLATE) == "decision"


def test_text_decides_when_the_title_says_nothing():
    summons = "The driver and team representative are required to report to the Stewards at 16:00"
    assert classify("Car 01; CDS not functioning", summons) == "summons"
    assert classify("Garage Doors", "The doors of the garages must stay closed.") == "unknown"


def test_a_generic_decision_title_on_a_review_text_is_a_review():
    review = "The Stewards received a Petition for Review pursuant to Article 14.1.1 of the Code."
    assert classify("DOC 99 - Decision - Car 10", review) == "right_of_review"


def test_without_text_the_title_decides():
    assert classify("Recalled - Doc 17 - Infringement - Car 1", None) == "decision"
    assert classify("Recalled - Doc 12 - PU elements used", None) == "unknown"


@pytest.mark.parametrize("fixture", FIXTURES, ids=ids(FIXTURES))
def test_kind_of_every_fixture_document(fixture):
    text = None if fixture["status"] == "recalled" else fixture_text(fixture["id"]).norm
    assert classify(fixture["title"], text) == fixture["expected"]["kind"]


def test_a_report_of_the_technical_delegate_is_other_whatever_its_title():
    report = (
        "Technical Delegate’s Report\nmechanics were working on car number 6.\n"
        "I am referring this matter to the Stewards for their consideration."
    )
    assert classify("Doc 81 - Car 6 - Alleged Race suspension infringement", report) == "other"
    assert classify("Doc 41 - Car 01; CDS not functioning", report) == "other"


def test_a_permission_that_mentions_a_review_hearing_is_a_decision():
    text = (
        "The Stewards permit a curfew exemption for the team representatives involved in the\n"
        "Example F1 Team right of review hearing."
    )
    assert classify("Decision - Curfew Exemption", text) == "decision"


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("Decision - Car 47 - Withdrawal", "decision"),
        ("Doc 28 - Decision - Car 18 - Withdrawal from the Competition", "decision"),
        ("Infringement - Car 11 - Team Radio Communication", "decision"),
        ("Summons - Car 11 - Team Radio Communication", "summons"),
        ("Decision - Haas Protest", "protest"),
        ("Decision - Scuderia Ferrari - Right of Review", "right_of_review"),
        ("Stewards Communication - Haas Right of Review", "other"),
        ("DOC 104 - Mercedes - Withdrawal Right of Review", "other"),
    ],
)
def test_a_title_that_opens_with_its_kind_keeps_it(title, kind):
    assert kind_from_title(title) == kind


def test_a_competition_visa_is_never_a_review():
    text = "F1 VISA INFORMATION\nProtest Fee €20,000\nRight of Review Fee €20,000\n"
    assert classify("Doc 1 - Competition Visa", text) == "other"
