"""The `fixed` chunks: text cut by size, without looking at its structure (spec 05).

They are for the baselines. A regulation issue is one text, its articles in reading order, and it
is cut across them: half of the articles are under 182 characters, so cutting inside each one would
only copy `structure`. Each chunk lists the articles it overlaps. A decision is cut on its own.

A chunk ends after the last space that fits in `chars`, so no word is cut, and the space stays in
it: without overlap, joining the chunks gives back the text. With overlap, a chunk starts at the
first word of the last `overlap` characters of the one before. There is no context header.
"""

import re
from bisect import bisect_right
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import ClassVar

from src.common import refs
from src.index.chunker import decision_text
from src.index.config import FixedConfig
from src.index.headers import ArticleVersion, Decision

_ROMAN = {"i": 1, "v": 5, "x": 10}
# "Chapter IV", a number, or a letter or roman numeral in lower case
_REF_PARTS = re.compile(r"Chapter ([IVX]+)|(\d+)|(?<![A-Za-z])([a-z]+)(?![A-Za-z])")


@dataclass(frozen=True)
class Issue:
    """A regulation issue with the versions in force in it, in any order."""

    issue_id: int
    articles: tuple[ArticleVersion, ...]


@dataclass(frozen=True)
class FixedChunk:
    """It has exactly one of `issue_id` and `decision_id`. The two class attributes let the index
    treat it like a `structure` chunk, which has them as fields."""

    article_id: ClassVar[None] = None
    context_header: ClassVar[str] = ""

    issue_id: int | None
    decision_id: int | None
    chunk_index: int
    text: str
    article_ids: tuple[int, ...] = ()  # the ones it overlaps, in reading order


def build_fixed(
    issues: Iterable[Issue], decisions: Iterable[Decision], config: FixedConfig
) -> list[FixedChunk]:
    chunks = []
    for issue in issues:
        chunks += cut_issue(issue, config)
    for decision in decisions:
        text = decision_text(decision)
        chunks += [
            FixedChunk(None, decision.decision_id, index, text[start:end])
            for index, (start, end) in enumerate(spans(text, config))
        ]
    return chunks


def cut_issue(issue: Issue, config: FixedConfig) -> list[FixedChunk]:
    text, places = issue_text(issue)
    starts = [start for start, _, _ in places]
    chunks = []
    for index, (start, end) in enumerate(spans(text, config)):
        # from the last article that starts at `start` or before, to the last that starts in it
        first = max(bisect_right(starts, start) - 1, 0)
        covered = tuple(
            article_id
            for begins, ends, article_id in places[first:]
            if begins < end and text[max(begins, start) : min(ends, end)].strip()
        )
        chunks.append(FixedChunk(issue.issue_id, None, index, text[start:end], covered))
    return chunks


def issue_text(issue: Issue) -> tuple[str, list[tuple[int, int, int]]]:
    """The whole text, and the start, end and id of each article in it."""
    lines, places, position = [], [], 0
    for article in sorted(issue.articles, key=reading_order):
        line = _article_text(article)
        places.append((position, position + len(line), article.article_id))
        lines.append(line)
        position += len(line) + 1  # the line break
    return "\n".join(lines), places


def _article_text(article: ArticleVersion) -> str:
    """Reference and title in a line, then the text; without a title, the text goes in that line.
    An article with only a title has it as its text too: it is written once."""
    if not article.title:
        return f"{article.ref} {article.text}".rstrip()
    heading = f"{article.ref} {article.title}"
    same = article.text.split() == article.title.split()
    return heading if same or not article.text else f"{heading}\n{article.text}"


def reading_order(article: ArticleVersion) -> tuple:
    """`B1.10` after `B1.9`, `34.14b` after `34.14a` and `B1.9.6b.iv` before `B1.9.6b.v`, each one
    after its parent; the letters of a level go before its numbers, as in `Article 2.5.5` of
    Appendix H. The references of the guidelines are titles: they keep the order in which
    they were stored."""
    if article.code == refs.GUIDELINES:
        return (article.article_id,)
    places: list[tuple[int, int]] = []
    letters = 0
    for chapter, number, word in _REF_PARTS.findall(article.ref):
        if chapter or number:
            places.append((1, int(number) if number else _roman(chapter.lower())))
            letters = 0
        else:
            letters += 1  # the first one is a letter, the second a roman numeral
            places.append((0, _roman(word) if letters == 2 else ord(word)))
    return tuple(places)


def _roman(numeral: str) -> int:
    total = 0
    for sign, following in zip(numeral, [*numeral[1:], "i"], strict=True):
        value = _ROMAN[sign]
        total += -value if value < _ROMAN[following] else value
    return total


def spans(text: str, config: FixedConfig) -> Iterator[tuple[int, int]]:
    """The start and end of each chunk."""
    start = last_end = 0
    while len(text) - start > config.chars:
        limit = start + config.chars
        end = limit
        while end > last_end and not text[end - 1].isspace():
            end -= 1
        if end <= last_end:  # a word longer than the room left: it has to be cut
            end = limit
        yield start, end
        start, last_end = _next_start(text, end, config.overlap), end
    if text:
        yield start, len(text)


def _next_start(text: str, end: int, overlap: int) -> int:
    start = max(end - overlap, 0)
    while 0 < start < end and not text[start - 1].isspace():
        start += 1
    return start
