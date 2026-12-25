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
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from src.common import refs

CODE_NAMES = {
    refs.F1_REGULATIONS: "F1 Regulations",
    refs.F1_SPORTING_REGULATIONS: "F1 Sporting Regulations",
    refs.ISC: "International Sporting Code",
    refs.GUIDELINES: "FIA Stewards' Guidelines",
}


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
