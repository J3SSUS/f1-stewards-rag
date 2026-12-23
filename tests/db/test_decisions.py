import pytest
from psycopg import errors


def test_new_decision_is_in_force(schema, insert, decision):
    insert("decisions", **decision)
    row = schema.execute("select outcome_status, penalty_suspended from decisions").fetchone()
    assert row == ("in_force", False)


@pytest.mark.parametrize("status", ["amended", "rescinded"])
def test_changed_outcome_needs_the_document_that_changed_it(insert, document, decision, status):
    with pytest.raises(errors.CheckViolation, match="changed_outcome_names_its_document"):
        insert("decisions", **decision, outcome_status=status)
    review = document(98, kind="right_of_review")
    insert("decisions", **decision, outcome_status=status, outcome_doc_id=review)


def test_a_document_holds_one_decision(insert, decision):
    insert("decisions", **decision)
    with pytest.raises(errors.UniqueViolation):
        insert("decisions", **decision)


def test_a_decision_accepts_several_cars_once_each(schema, insert, decision):
    decision_id = insert("decisions", **decision)
    insert("decision_cars", decision_id=decision_id, car=12, driver="A", competitor="Team A")
    insert("decision_cars", decision_id=decision_id, car=43, driver="B", competitor="Team B")
    with pytest.raises(errors.UniqueViolation):
        insert("decision_cars", decision_id=decision_id, car=12, driver="A", competitor="Team A")
    assert schema.execute("select count(*) from decision_cars").fetchone() == (2,)


def test_a_decision_against_a_team_is_stored_once(insert, decision):
    decision_id = insert("decisions", **decision)
    insert("decision_cars", decision_id=decision_id, competitor="Team A")
    with pytest.raises(errors.UniqueViolation):
        insert("decision_cars", decision_id=decision_id, competitor="Team A")


def test_citation_can_wait_for_its_article(schema, insert, decision):
    decision_id = insert("decisions", **decision)
    insert("decision_citations", decision_id=decision_id, code="F1_REGULATIONS", ref="B1.6.2a")
    row = schema.execute("select article_id, resolution from decision_citations").fetchone()
    assert row == (None, "unresolved")


@pytest.fixture
def citation(insert, decision) -> dict:
    """Values of a citation, ready to insert. Its decision is already stored."""
    decision_id = insert("decisions", **decision)
    return {"decision_id": decision_id, "code": "F1_SPORTING_REGULATIONS", "ref": "34.14a"}


@pytest.mark.parametrize("resolution", ["exact", "parent", "uncertain"])
def test_a_resolved_citation_has_an_article(insert, citation, article, resolution):
    with pytest.raises(errors.CheckViolation, match="only_unresolved_citations_lack_an_article"):
        insert("decision_citations", **citation, resolution=resolution)
    article_id = insert("articles", **article)
    insert("decision_citations", **citation, resolution=resolution, article_id=article_id)


def test_an_unresolved_citation_has_no_article(insert, citation, article):
    article_id = insert("articles", **article)
    with pytest.raises(errors.CheckViolation, match="only_unresolved_citations_lack_an_article"):
        insert("decision_citations", **citation, resolution="unresolved", article_id=article_id)


def test_an_unknown_resolution_is_rejected(insert, citation, article):
    article_id = insert("articles", **article)
    with pytest.raises(errors.CheckViolation, match="citation_resolution_is_known"):
        insert("decision_citations", **citation, resolution="guess", article_id=article_id)


def test_link_can_point_to_a_document_that_is_not_loaded(schema, insert, document, event_id):
    link = {
        "from_doc_id": document(98, kind="right_of_review"),
        "relation": "reviews",
        "to_event_id": event_id,
        "to_doc_number": 80,
    }
    insert("document_links", **link)
    assert schema.execute("select to_doc_id from document_links").fetchone() == (None,)
    with pytest.raises(errors.UniqueViolation):
        insert("document_links", **link)
