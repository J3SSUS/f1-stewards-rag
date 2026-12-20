from src.ingestion.decision_overrides import correct_fields, load_decision_overrides
from src.ingestion.run import Pipeline, Report

SHIFTED = """Document 64
The Stewards have considered the following matter and determine the following:
No / Driver 11 - Ada Example
Competitor Example F1 Team
Fact Breach of Article 34.7 of the FIA Formula One Sporting Regulations.
Infringement 5 second time penalty.
Decision Car 11 exceeded the pit lane speed limit by 2.1 km/h.
"""


def _parse(event):
    pipeline = Pipeline(conn=None)
    pipeline.report = Report()
    title = "Doc 64 - Infringement - Car 11 - Pit Lane Speeding"
    return pipeline, pipeline.parse(title, SHIFTED, 64, 2024, event, 1).decision


def test_shifted_fields_go_back_to_their_place():
    pipeline, decision = _parse("Austrian Grand Prix")
    assert decision.fields["fact"].startswith("Car 11 exceeded")
    assert decision.fields["infringement"].startswith("Breach of Article 34.7")
    assert decision.fields["decision"] == "5 second time penalty."
    assert (decision.penalty_type, decision.penalty_value) == ("time_penalty", 5)
    assert decision.citations == [("F1_SPORTING_REGULATIONS", "34.7")]
    assert pipeline.report.unknown_penalties == []


def test_the_same_number_of_another_event_is_not_touched():
    _, decision = _parse("Dutch Grand Prix")
    assert decision.penalty_type == "other"


def test_a_decision_without_an_override_keeps_its_fields():
    fields = {"decision": "A fine."}
    assert correct_fields(fields, 2022, "Dutch Grand Prix", 1, load_decision_overrides()) == fields
