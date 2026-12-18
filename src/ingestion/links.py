"""`document_links` of a document and `outcome_status` of decisions (spec 02, links and outcome).

`links_of` reads one document. `outcomes` recomputes the status of every decision from the
`reviews` links, newest review first: the first one that rescinds or amends decides it, reviews
that leave it unchanged are skipped, and `admits_review` and `appeals` never count. A review the
rules cannot read (`outcome` None) has no effect until `config/outcome_overrides.json` settles it.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from src.common.config import ROOT
from src.ingestion.events import normalise_event_name
from src.ingestion.parsers.review import (
    ADMISSION,
    AMENDED,
    RESCINDED,
    cited_documents,
    review_outcome,
)

OVERRIDES = ROOT / "config" / "outcome_overrides.json"

DECIDES, SUMMONS, ADMITS_REVIEW = "decides", "summons", "admits_review"
REVIEWS, APPEALS = "reviews", "appeals"

# "summoned (document 37)", "summoned the drivers and team representatives (documents 68 & 69)"
_SUMMONED = re.compile(
    r"summon\w*[^().]{0,60}\(\s*documents?\s*(?:numbers?|numbered|nos?\.?)?([^)]*)\)", re.I
)
_RANGE = re.compile(r"(\d{1,3})\s*(?:to|-|–)\s*(\d{1,3})")
_INTENTION_TO_APPEAL = re.compile(r"\bintention\s+to\s+appeal\b", re.I)


@dataclass(frozen=True)
class Link:
    relation: str
    doc_number: int
    event: str | None = None  # None: the event of the citing document (always the same season)


@dataclass(frozen=True)
class ReviewRead:
    links: list[Link]
    outcome: str | None  # rescinded, amended, unchanged, admission, or None: unread


class OutcomeOverride(BaseModel):
    season: int
    event: str
    doc_number: int
    outcome: str
    reviews: list[int] | None = None  # the decisions, when the text cites none by number
    reason: str


def load_overrides(path: Path = OVERRIDES) -> list[OutcomeOverride]:
    return [OutcomeOverride(**item) for item in json.loads(path.read_text("utf-8"))["overrides"]]


def _numbers(group: str) -> list[int]:
    numbers: list[int] = []
    for match in _RANGE.finditer(group):
        numbers += range(int(match.group(1)), int(match.group(2)) + 1)
    numbers += [int(n) for n in re.findall(r"\d{1,3}", _RANGE.sub("", group))]
    return sorted(dict.fromkeys(numbers))


def _other_event(citation, event: str, sponsor_words) -> str | None:
    if not citation.event:
        return None
    same = normalise_event_name(citation.event, sponsor_words) == normalise_event_name(
        event, sponsor_words
    )
    return None if same else citation.event


def _cited(relation, text, own_number, event, sponsor_words) -> list[Link]:
    citation = cited_documents(text, own_number, decision_only=relation == SUMMONS)
    if not citation:
        return []
    other = _other_event(citation, event, sponsor_words)
    return [Link(relation, n, other) for n in citation.numbers]


def read_review(text: str, own_number: int | None, event: str, sponsor_words=()) -> ReviewRead:
    outcome = review_outcome(text)
    relation = ADMITS_REVIEW if outcome == ADMISSION else REVIEWS
    return ReviewRead(_cited(relation, text, own_number, event, sponsor_words), outcome)


def links_of(
    kind: str, text: str, own_number: int | None, event: str, title: str = "", sponsor_words=()
) -> list[Link]:
    """The outgoing links of one document; the target event is None when it is the same event."""
    if _INTENTION_TO_APPEAL.search(title) or _INTENTION_TO_APPEAL.search(text[:1500]):
        return _cited(APPEALS, text, own_number, event, sponsor_words)
    if kind == "decision":
        match = _SUMMONED.search(text)
        return (
            [Link(DECIDES, n) for n in _numbers(match.group(1)) if n != own_number] if match else []
        )
    if kind == "summons":
        return _cited(SUMMONS, text, own_number, event, sponsor_words)
    if kind == "right_of_review":
        return read_review(text, own_number, event, sponsor_words).links
    return []


@dataclass(frozen=True)
class Review:
    """A loaded review: its document, the decisions it reviews, and its outcome."""

    doc_id: int
    published_at: object  # anything ordered: newest first
    targets: list[int]  # decision doc ids
    outcome: str | None


def outcomes(reviews: list[Review]) -> dict[int, tuple[str, int | None]]:
    """`outcome_status` and `outcome_doc_id` of every decision that has a review."""
    status: dict[int, tuple[str, int | None]] = {}
    for review in sorted(reviews, key=lambda r: r.published_at, reverse=True):
        for target in review.targets:
            status.setdefault(target, ("in_force", None))
            if status[target][1] is None and review.outcome in (RESCINDED, AMENDED):
                status[target] = (review.outcome, review.doc_id)
    return status


@dataclass(frozen=True)
class Settled:
    links: list[Link]
    outcome: str | None
    via: str  # "rules", "override", or "unread": listed in the report, no effect


def settle(
    read: ReviewRead, season: int, event: str, doc_number: int, overrides: list[OutcomeOverride]
) -> Settled:
    """A review's links and outcome after `config/outcome_overrides.json`."""
    for item in overrides:
        if (item.season, item.event, item.doc_number) == (season, event, doc_number):
            links = read.links
            if item.reviews is not None:
                links = [Link(REVIEWS, n) for n in item.reviews]
            elif item.outcome != ADMISSION:
                links = [Link(REVIEWS, link.doc_number, link.event) for link in links]
            return Settled(links, item.outcome, "override")
    if read.outcome is None or not read.links:
        return Settled(read.links, None, "unread")
    return Settled(read.links, read.outcome, "rules")
