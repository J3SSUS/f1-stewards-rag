"""The text of the chunks of an article version or a decision (spec 04).

A decision is always one chunk: `decision_text`. For an article, a text up to the limit is one
chunk, and a longer one is cut only after a line that ends a sentence or a list item (`.` or `;`),
as close to the limit as possible, without overlap. Joining the parts with a line break gives back
the stored text.

The lines are those of the PDF, so a line can end in a full stop in the middle of a sentence:
"for part of a Competition (e.g." or "in process ii." followed by "above". `_ends_sentence` leaves
those out.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from src.index.config import IndexConfig
from src.index.headers import (
    ArticleVersion,
    ArticleVersions,
    Decision,
    article_header,
    decision_header,
)

ABBREVIATIONS = frozenset(
    "e.g. i.e. art. arts. no. nos. ch. chap. cpt. app. para. paras. cf. vs. approx. fig.".split()
)
# A line with nothing but the marker of a list item: "a.", "2.1.", "iv."
LONE_MARKER = re.compile(r"(?:[a-zA-Z]|[ivx]+|\d+(?:\.\d+)*)\.")
# The start of a list item in lower case: "b. ", "iv) ", or the bullet "o"
LOWER_CASE_ITEM = re.compile(r"(?:(?:[a-z]|[ivx]+)[.)]|o)(?:\s|$)")


@dataclass(frozen=True)
class Chunk:
    """A `structure` chunk, with exactly one of `article_id` and `decision_id`."""

    article_id: int | None
    decision_id: int | None
    chunk_index: int
    context_header: str
    text: str


def build_chunks(
    articles: Iterable[ArticleVersion], decisions: Iterable[Decision], config: IndexConfig
) -> list[Chunk]:
    """Every chunk that the index should have."""
    articles = list(articles)
    versions = ArticleVersions(articles)
    chunks = []
    for article in articles:
        header = article_header(article, versions, config.max_parent_chars)
        parts = split_text(article.text, config.max_article_chars)
        chunks += [
            Chunk(article.article_id, None, index, header, part) for index, part in enumerate(parts)
        ]
    for decision in decisions:
        header = decision_header(decision)
        chunks.append(Chunk(None, decision.decision_id, 0, header, decision_text(decision)))
    return chunks


def decision_text(decision: Decision) -> str:
    """`Fact` and `Reason`, one per line, with `Decision` in place of a missing `Reason`."""
    lines = [decision.fact, decision.reason or decision.decision]
    return "\n".join(line for line in lines if line)


def _ends_sentence(line: str, following: str) -> bool:
    """Whether the text can be cut between these two lines."""
    if line.endswith(";"):
        return True
    if not line.endswith(".") or LONE_MARKER.fullmatch(line.strip()):
        return False
    if line.split()[-1].lstrip("([\"'“‘").lower() in ABBREVIATIONS:
        return False
    return not following[:1].islower() or LOWER_CASE_ITEM.match(following) is not None


def split_text(text: str, limit: int) -> list[str]:
    """The parts of a text, each of at most `limit` characters where a cut allows it.

    If there is no place to cut before the limit, the part runs to the next one: see `oversized`.
    """
    parts = []
    start = 0
    while len(text) - start > limit:
        cut = _next_cut(text, start, limit)
        if cut is None:
            break
        parts.append(text[start:cut])
        start = cut + 1  # the line break belongs to no part
    parts.append(text[start:])
    return parts


def _next_cut(text: str, start: int, limit: int) -> int | None:
    """The position of the line break where the part that begins at `start` ends."""
    best = None
    line_start = start
    while (line_end := text.find("\n", line_start)) != -1:
        if best is not None and line_end - start > limit:
            break
        next_end = text.find("\n", line_end + 1)
        following = text[line_end + 1 : next_end if next_end != -1 else len(text)]
        if _ends_sentence(text[line_start:line_end], following):
            best = line_end
            if line_end - start > limit:
                break
        line_start = line_end + 1
    return best


def oversized(parts: list[str], limit: int) -> list[int]:
    """The indexes of the parts over the limit, for the report."""
    return [index for index, part in enumerate(parts) if len(part) > limit]
