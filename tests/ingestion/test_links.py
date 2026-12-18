"""Links between documents, review outcomes and `outcome_status`. Hand-written texts use the
real wording with invented teams; the corpus tests run over the cached fixture PDFs."""

import pytest

from src.ingestion.events import load_aliases
from src.ingestion.links import (
    Link,
    OutcomeOverride,
    Review,
    links_of,
    load_overrides,
    outcomes,
    read_review,
    settle,
)
from src.ingestion.parsers.review import cited_documents, review_outcome
from tests.ingestion.corpus import FIXTURES, fixture_text, ids

ALIASES = load_aliases()
SPONSORS = ALIASES.sponsor_words

REVIEW_OF_ANOTHER_EVENT = """From The Stewards      Document 57
1. On June 30, 2023 the Stewards received a petition from Example F1 Team requesting a Right of
Review in accordance with Article 14 of the FIA International Sporting Code.
2. The request related to the Decision of the Stewards contained in document number 58 from the
2023 Canadian Grand Prix which imposed a 5 second time penalty on Car 4.
3. A hearing was convened and concerned parties were summoned (document numbers 31 and 32).
19. Therefore, the Petition for the Right of Review is REJECTED because there is no significant,
new, relevant element that was unavailable to Example at the time of the decision.
"""

ADMISSION = """From The Stewards      Document 98
The Stewards have received in writing two petitions from Example Team for them to review the
Decisions contained in Documents 73 and 75, rendered by the Stewards at the 2026 Monaco
Formula 1 Grand Prix.
The Stewards, having examined the petitions, summoned and heard the team representatives
(Documents numbered 94, 95, 96 and 97) determine the following:
Decision 1: The petition of review in relation to the first petition is admissible.
Decision 3: There is a significant and relevant new element which was unavailable to the Stewards.
Accordingly Part 2 of the Hearing will be conducted.
"""

RESULT = """From The Stewards      Document 99
1. The Stewards, having received two petitions for a Right of Review (Documents 73 and 75),
having summoned (Documents 94, 95, 96 and 97) representatives of the parties and having
determined that there is a new element (refer Part 1 of this hearing and Document 98) have
reconvened.
46. In relation to the penalty applied to Car 10 in Document 73, we determine that the penalty
be rescinded.
"""

NOTICE_OF_APPEAL = """From The Stewards      Document 60
Example Racing has notified the Stewards of its intention to appeal against the decision of the
Stewards, Document 57, Breach of Article 33.3 of the FIA Formula One Sporting Regulations, in
relation to Car 44.
"""


def test_a_review_of_a_decision_of_another_event_of_the_season():
    citation = cited_documents(REVIEW_OF_ANOTHER_EVENT, 57)
    assert citation.numbers == (58,) and citation.event == "Canadian Grand Prix"
    read = read_review(REVIEW_OF_ANOTHER_EVENT, 57, "Austrian Grand Prix", SPONSORS)
    assert read.links == [Link("reviews", 58, "Canadian Grand Prix")]
    assert read.outcome == "unchanged"


def test_summonses_and_the_own_number_are_not_cited_decisions():
    assert cited_documents(RESULT, 99).numbers == (73, 75)


def test_monaco_admission_then_result():
    admission = read_review(ADMISSION, 98, "Monaco Grand Prix", SPONSORS)
    assert admission.outcome == "admission"
    assert admission.links == [Link("admits_review", 73), Link("admits_review", 75)]
    result = read_review(RESULT, 99, "Monaco Grand Prix", SPONSORS)
    assert result.outcome == "rescinded"
    assert result.links == [Link("reviews", 73), Link("reviews", 75)]
    status = outcomes(
        [
            Review(98, 1, [73, 75], "admission"),  # never changes the status
            Review(99, 2, [73, 75], "rescinded"),
        ]
    )
    assert status == {73: ("rescinded", 99), 75: ("rescinded", 99)}


def test_outcome_wording():
    assert review_outcome("we determine to rescind the Decision") == "rescinded"
    assert review_outcome("the penalty on Car 12 in Document number 43 is removed") == "rescinded"
    assert review_outcome("the original decision needed to be reversed") == "rescinded"
    assert review_outcome("the penalty is reduced to 5 seconds") == "amended"
    assert review_outcome("the drive through is replaced by a time penalty") == "amended"
    assert review_outcome("We accordingly dismissed the petition for review") == "unchanged"
    assert review_outcome("there is no significant and relevant new element") == "unchanged"


def test_wording_of_several_outcomes_or_of_none_is_unread():
    assert review_outcome("The penalty be rescinded. The classification shall be amended.") is None
    assert review_outcome("The Stewards heard the parties.") is None


def test_newest_review_first_and_unchanged_reviews_are_skipped():
    status = outcomes(
        [
            Review(10, 1, [5], "amended"),
            Review(11, 2, [5], "unchanged"),  # a later rejected petition does not undo it
            Review(12, 3, [6], "unchanged"),
        ]
    )
    assert status == {5: ("amended", 10), 6: ("in_force", None)}


def test_an_override_settles_an_unread_review():
    read = read_review(
        RESULT.replace("rescinded", "rescinded and amended"), 99, "Monaco Grand Prix"
    )
    assert read.outcome is None
    unread = settle(read, 2026, "Monaco Grand Prix", 99, [])
    assert (unread.outcome, unread.via) == (None, "unread")
    override = OutcomeOverride(
        season=2026, event="Monaco Grand Prix", doc_number=99, outcome="rescinded", reason="r"
    )
    settled = settle(read, 2026, "Monaco Grand Prix", 99, [override])
    assert (settled.outcome, settled.via) == ("rescinded", "override")
    assert settled.links == [Link("reviews", 73), Link("reviews", 75)]


def test_an_override_names_the_decisions_a_review_cites_without_number():
    read = read_review("Our original decision needed to be reversed.", 53, "Saudi Arabian GP")
    assert (
        read.links == [] and settle(read, 2023, "Saudi Arabian Grand Prix", 53, []).via == "unread"
    )
    override = next(o for o in load_overrides() if o.doc_number == 53)
    settled = settle(read, 2023, "Saudi Arabian Grand Prix", 53, [override])
    assert settled.links == [Link("reviews", 51)] and settled.outcome == "rescinded"


def test_an_unread_review_has_no_effect():
    assert outcomes([Review(99, 1, [73], None)]) == {73: ("in_force", None)}


def test_a_notice_of_intention_to_appeal_links_to_the_decision():
    links = links_of("other", NOTICE_OF_APPEAL, 60, "Dutch Grand Prix", "Notice of appeal")
    assert links == [Link("appeals", 57)]


def test_a_decision_links_to_its_summonses():
    text = "Document 80\nThe Stewards summoned the drivers (documents 68 & 69), heard from them"
    assert links_of("decision", text, 80, "X") == [Link("decides", 68), Link("decides", 69)]
    text = "Document 21\nThe Stewards summoned (document numbers 17 to 19) and heard"
    assert [link.doc_number for link in links_of("decision", text, 21, "X")] == [17, 18, 19]


# --- corpus ---------------------------------------------------------------------------------------

PUBLISHED = [f for f in FIXTURES if f["status"] == "published"]
REVIEWS = [f for f in PUBLISHED if f["expected"]["kind"] == "right_of_review"]


def _event(fixture) -> str:
    return ALIASES.aliases.get(fixture["event"], fixture["event"])


def _settled(fixture):
    expected = fixture["expected"]
    text = fixture_text(fixture["id"]).norm
    read = read_review(text, expected["doc_number"], _event(fixture), SPONSORS)
    return settle(
        read, fixture["season"], _event(fixture), expected["doc_number"], load_overrides()
    )


def _as_dicts(links):
    dicts = [{"relation": link.relation, "doc_number": link.doc_number} for link in links]
    for item, link in zip(dicts, links, strict=True):
        if link.event:
            item["event"] = link.event
    return dicts


@pytest.mark.parametrize("fixture", PUBLISHED, ids=ids(PUBLISHED))
def test_links_of_every_fixture_document(fixture):
    expected = fixture["expected"]
    text = fixture_text(fixture["id"]).norm
    links = links_of(
        expected["kind"], text, expected["doc_number"], _event(fixture), fixture["title"], SPONSORS
    )
    assert _as_dicts(links) == expected.get("links", [])


@pytest.mark.parametrize("fixture", REVIEWS, ids=ids(REVIEWS))
def test_outcome_of_every_fixture_review(fixture):
    review = fixture["expected"]["review"]
    settled = _settled(fixture)
    assert settled.outcome == review["outcome"]
    assert settled.via == review.get("via", "rules")


def test_outcome_status_of_the_fixture_decisions():
    key = {(f["season"], _event(f), f["expected"]["doc_number"]): i for i, f in enumerate(FIXTURES)}
    reviews = []
    for fixture in REVIEWS:
        settled = _settled(fixture)
        targets = [
            key[(fixture["season"], link.event or _event(fixture), link.doc_number)]
            for link in settled.links
            if link.relation == "reviews"
            and (fixture["season"], link.event or _event(fixture), link.doc_number) in key
        ]
        reviews.append(
            Review(FIXTURES.index(fixture), fixture["published_at"], targets, settled.outcome)
        )
    status = outcomes(reviews)
    for i, fixture in enumerate(FIXTURES):
        expected = fixture["expected"].get("outcome")
        if not expected:
            continue
        got, by = status.get(i, ("in_force", None))
        assert got == expected["status"], fixture["id"]
        if "by_doc_number" in expected:
            assert FIXTURES[by]["expected"]["doc_number"] == expected["by_doc_number"]


def test_a_summons_cites_a_decision_not_the_event_notes():
    text = (
        "Document 76\nThe driver is required to report to the Stewards at 18:00.\n"
        "Reason Alleged breach of Article 12.2.1.i of the International Sporting Code - "
        "non-compliance with Race Director’s Event Note (item 13.6, document 48)."
    )
    assert links_of("summons", text, 76, "Monaco Grand Prix") == []
