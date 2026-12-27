"""The context header of a chunk (spec 04): what its text does not say about itself.

Header of an article, one part per line, without the parts that have no data:

    F1 Regulations, Section B, in force from 2026-02-27
    B1.9.5i
    ORGANISATION OF A COMPETITION > Incidents, Infringements & Penalties > Penalties for ...
    In the event of an incident during any TTCS, the stewards may impose any one of the ...

The third line has the titles of the ancestors and its own; the last one, the opening text of the
parent. Both come from the versions in force when this version started, so a later change of an
ancestor does not change the header, and an unchanged article keeps its chunk and its vector.
For the same reason there is a start date and no end date.

Header of a decision:

    Stewards' decision, Austrian Grand Prix 2023, Race
    Penalty: 5 second time penalty
    Outcome: in force

The penalty is written from the normalised columns, not copied from `Decision`. Cars, drivers and
cited articles are not in the header: they are filters.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from src.common import refs

CODE_NAMES = {
    refs.F1_REGULATIONS: "F1 Regulations",
    refs.F1_SPORTING_REGULATIONS: "F1 Sporting Regulations",
    refs.ISC: "International Sporting Code",
    refs.GUIDELINES: "FIA Stewards' Guidelines",
}

# With and without `penalty_value`: some documents do not state the seconds or the places
PENALTY_NAMES = {
    "time_penalty": ("{} second time penalty", "time penalty"),
    "drive_through": (None, "drive-through penalty"),
    "stop_and_go": ("{} second stop-and-go penalty", "stop-and-go penalty"),
    "grid_drop": ("{} place grid drop", "grid drop"),
    "pit_lane_start": (None, "pit lane start"),
    "fine": ("{} euro fine", "fine"),
    "reprimand": (None, "reprimand"),
    "warning": (None, "warning"),
    "disqualification": (None, "disqualification"),
    "lap_time_deleted": (None, "lap time deleted"),
    "no_further_action": (None, "no further action"),
    "other": (None, None),  # permissions, schedule changes and one-off penalties: says nothing
}


@dataclass(frozen=True)
class Decision:
    decision_id: int
    season: int
    event: str
    session: str | None
    fact: str | None
    reason: str | None
    decision: str
    penalty_type: str
    penalty_value: Decimal | None
    penalty_points: int | None
    penalty_suspended: bool
    outcome_status: str


@dataclass(frozen=True)
class ArticleVersion:
    article_id: int
    code: str
    section: str | None
    ref: str
    parent_ref: str | None
    title: str | None
    text: str
    in_force_from: date
    in_force_to: date | None  # included; empty while in force


class ArticleVersions:
    """Every version of every article, to find the one in force on a date."""

    def __init__(self, versions: Iterable[ArticleVersion]) -> None:
        self._by_ref: dict[tuple[str, str], list[ArticleVersion]] = defaultdict(list)
        for version in versions:
            self._by_ref[version.code, version.ref].append(version)

    def in_force(self, code: str, ref: str, on: date) -> ArticleVersion | None:
        for version in self._by_ref.get((code, ref), ()):
            if version.in_force_from <= on and (
                version.in_force_to is None or on <= version.in_force_to
            ):
                return version
        return None

    def ancestors(self, article: ArticleVersion) -> list[ArticleVersion]:
        """From the top one to the parent, as they were when this version started."""
        found = []
        current = article
        while current.parent_ref:
            above = self.in_force(article.code, current.parent_ref, article.in_force_from)
            if above is None:
                break
            found.append(above)
            current = above
        return found[::-1]


def article_header(
    article: ArticleVersion, versions: ArticleVersions, max_parent_chars: int
) -> str:
    ancestors = versions.ancestors(article)
    titles = [_one_line(version.title) for version in [*ancestors, article] if version.title]
    lines = [
        _source_line(article),
        article.ref,
        " > ".join(titles),
        _opening_text(ancestors[-1], max_parent_chars) if ancestors else "",
    ]
    return "\n".join(line for line in lines if line)


def _source_line(article: ArticleVersion) -> str:
    # Only the F1 Regulations need the section: in the other codes it is part of the reference
    name = CODE_NAMES[article.code]
    if article.code == refs.F1_REGULATIONS and article.section:
        name += f", Section {article.section}"
    return f"{name}, in force from {article.in_force_from.isoformat()}"


def _opening_text(parent: ArticleVersion, limit: int) -> str:
    """The start of the text of the parent, or nothing when the parent is only a title."""
    text = _one_line(parent.text)
    if parent.title and text == _one_line(parent.title):
        return ""
    return cut_at_word(text, limit)


def cut_at_word(text: str, limit: int) -> str:
    """At most `limit` characters of a one-line text, without splitting a word."""
    if len(text) <= limit:
        return text
    head, space, _ = text[: limit + 1].rpartition(" ")
    return head.rstrip() if space else text[:limit]


def _one_line(text: str) -> str:
    return " ".join(text.split())


def decision_header(decision: Decision) -> str:
    source = f"Stewards' decision, {decision.event} {decision.season}"
    if decision.session:
        source += f", {decision.session}"
    lines = [source]
    if penalty := _penalty(decision):
        lines.append(f"Penalty: {penalty}")
    lines.append(f"Outcome: {decision.outcome_status.replace('_', ' ')}")
    return "\n".join(lines)


def _penalty(decision: Decision) -> str:
    with_value, name = PENALTY_NAMES[decision.penalty_type]
    if with_value and decision.penalty_value is not None:
        name = with_value.format(f"{decision.penalty_value.normalize():,f}")
    parts = [name] if name else []
    if decision.penalty_suspended:
        # The columns do not say how much: often only a part of a fine is suspended
        parts.append("suspended in full or in part")
    if points := decision.penalty_points:
        parts.append(f"{points} penalty point{'s' if points > 1 else ''}")
    return ", ".join(parts)
