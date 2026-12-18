"""Structure of the committed fixture set. The corpus tests of later steps read these values."""

import json
from pathlib import Path

import pytest

HERE = Path(__file__).parent
CORPUS = json.loads((HERE / "corpus.json").read_text("utf-8"))
EVENT_PAGES = sorted((HERE / "event_titles").glob("*.json"))

KINDS = {"decision", "summons", "right_of_review", "protest", "other", "unknown"}
PENALTIES = {
    "disqualification", "pit_lane_start", "grid_drop", "stop_and_go", "drive_through",
    "time_penalty", "lap_time_deleted", "fine", "reprimand", "warning", "no_further_action",
    "other",
}  # fmt: skip
CODES = {"F1_REGULATIONS", "F1_SPORTING_REGULATIONS", "ISC", "GUIDELINES"}
RELATIONS = {"summons", "decides", "admits_review", "reviews", "appeals"}
REVIEW_OUTCOMES = {"rescinded", "amended", "unchanged", "admission"}
BUCKETS = {"stewards", "not_stewards", "neither", "recalled"}


def test_ids_are_unique():
    ids = [fixture["id"] for fixture in CORPUS]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("path", [HERE / "corpus.json", *EVENT_PAGES], ids=lambda p: p.name)
def test_no_links_to_the_fia_files(path):
    # The URLs stay in the gitignored corpus_urls.local.json (spec 02)
    text = path.read_text("utf-8")
    assert "http" not in text and "fia.com" not in text


@pytest.mark.parametrize("fixture", CORPUS, ids=lambda f: f["id"])
def test_fixture_expected_values_are_well_formed(fixture):
    assert fixture["status"] in {"published", "recalled"}
    expected = fixture["expected"]
    assert expected["kind"] in KINDS
    assert isinstance(expected["doc_number"], int)

    decision = expected["decision"]
    if decision is not None:
        assert expected["kind"] == "decision"
        assert decision["cars"], "a decision concerns at least one car or team"
        assert decision["penalty"]["type"] in PENALTIES
        assert all(c["code"] in CODES and c["ref"] for c in decision["citations"])
    if fixture["status"] == "recalled":
        assert decision is None and not expected["links"]

    for link in expected["links"]:
        assert link["relation"] in RELATIONS
        assert isinstance(link["doc_number"], int)
    if "review" in expected:
        assert expected["kind"] == "right_of_review"
        assert expected["review"]["outcome"] in REVIEW_OUTCOMES
    if "outcome" in expected:
        assert expected["outcome"]["status"] in {"in_force", "amended", "rescinded"}


@pytest.mark.parametrize("path", EVENT_PAGES, ids=lambda p: p.name)
def test_event_pages_have_a_bucket_per_title(path):
    page = json.loads(path.read_text("utf-8"))
    assert page["titles"]
    assert all(item["bucket"] in BUCKETS for item in page["titles"])
