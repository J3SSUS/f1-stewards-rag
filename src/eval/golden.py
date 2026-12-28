"""Golden set: which article applies to an incident (spec 05).

One question per decision whose citations are all `exact`. The question is its `Fact` and
`Reason` without article references, and the answer is the version of each cited article that was
in force on the event date.

A reference is replaced by "the regulations", with the name of its code, so the sentence can still
be read: "a breach of Article 34.14 a) of the Sporting Regulations" is "a breach of the
regulations". Any other "article" becomes "rule". A number that is not a reference, such as a speed
or a lap time, stays.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from src.ingestion.resolve import EXACT

NEUTRAL = "the regulations"

_ART = r"(?i:\bArticles?|\bArts?\b\.?)"
# a), (a), .a, .L, a; then iii), (iii), .iii. After a space, a letter without ")" cannot be "a",
# which is usually a word: "Article 28.3 a penalty"
_LETTER = (
    r"(?:\s*\.?\s*\(?[a-z]\)|\.?[a-zA-Z](?![a-zA-Z])|\s[b-z](?![a-z'’])"
    r"|\s[a-z]\.(?=\s+(?:and|of)\b)|\s[a-z](?=\.(?:\s|$)))"
)
_ROMAN = r"(?:\s*\.?\s*\(?[ivx]+\)|\.[ivx]+(?![a-z]))"
_SUFFIX = rf"(?:{_LETTER}{_ROMAN}?)?"
_SECTION = rf"[A-F]\d+(?:\.\d+)+(?:\s\d(?=[a-z]\b))?{_SUFFIX}"  # B1.6.2a, and "B8.2 8b"
_DOTTED = rf"(?:{_SECTION}|\d+(?:\.\d+)+{_SUFFIX})"
_NUMBER = rf"(?:{_SECTION}|[A-F]?\d+(?:\.\d+)*{_SUFFIX})"
_AND = r"\s*(?:,\s*and\b|,|&|/|\band\b|\bor\b)\s*"
# After the first number of a list, a plain integer is not an article: "Article 28.3, 10 places"
_LIST = rf"(?:{_ART}\s*)+{_NUMBER}(?:{_AND}(?:{_ART}\s*{_NUMBER}|{_DOTTED}|\(?[a-z]\)))*"
_CHAPTER = r"(?i:Chapter|Chap\.?|Chp\.?|Cpt\.?|Ch\.?)\s*[IVX]+\b"
_APPENDIX = r"(?i:\bAppendix)\s+[A-Z]\b"
_OF = r"[\s,]*(?:\bof\s+)?(?:the\s+)?"
_APPENDIX_FIRST = (
    rf"{_APPENDIX}(?:{_OF}{_CHAPTER})?(?:{_OF}(?:{_LIST}|(?i:Rule)\s*{_NUMBER}|{_DOTTED}))?"
)
_ARTICLE_FIRST = rf"{_LIST}(?:{_OF}{_CHAPTER})?(?:{_OF}{_APPENDIX})?"
# "Formaula One" and "Formula Sporting" are in the documents
_CODE = (
    r"(?:(?:\d{4}|FIA|Form\w+|One|1|F1|International|Sporting|Technical|Financial)\s+)*"
    r"(?:[Rr]egulations?|Code|ISC|SR)\b(?:\s*\((?:SR|ISC)\))?"
)
_OF_CODE = rf"(?:[\s,]*\b(?:of|in|from)\s+(?:the\s+)?{_CODE})?"
_CITATION = rf"(?:(?:{_CODE}[\s,]+)?(?:{_APPENDIX_FIRST}|{_ARTICLE_FIRST}){_OF_CODE})"
_CITATIONS = re.compile(
    rf"(?:\bthe\s+)?{_CITATION}(?:{_AND}(?:the\s+)?(?:{_CITATION}|{_SECTION}{_OF_CODE}))*"
)

# The word Article is missing: "in accordance with 28.3.", or "B1.6.2a" anywhere. Not a quantity
_UNIT = r"(?:km|kph|mph|s\b|sec|m\b|mm|kg|bar|%|°|:|met(?:re|er)s?|minutes?|places?|laps?)"
_BARE = re.compile(
    rf"(?P<before>\b(?:with|breach\s+of|under|per|by|prescribed\s+in)\s+)"
    rf"{_DOTTED}(?!\.?\d|\s*{_UNIT})(?:{_AND}{_DOTTED}(?!\.?\d|\s*{_UNIT}))*{_OF_CODE}"
    rf"|\b{_SECTION}{_OF_CODE}"
)
_WORD = re.compile(r"\barticle(s?)\b", re.I)
_SENTENCE_START = re.compile(rf"(^|[.!?:][\"”’)]*\s+){NEUTRAL}")


def question_text(fact: str | None, reason: str | None) -> str:
    """`Fact` and `Reason` in one line, without article references. Both sets ask this."""
    text = " ".join(" ".join(part for part in (fact, reason) if part).split())
    text = _CITATIONS.sub(NEUTRAL, text)
    text = _BARE.sub(lambda m: (m["before"] or "") + NEUTRAL, text)
    text = _WORD.sub(lambda m: "rule" + m[1].lower(), text)
    return _SENTENCE_START.sub(lambda m: m[1] + NEUTRAL.capitalize(), text)


def references_left(text: str, cited: Iterable[str]) -> list[str]:
    """What still gives the answer away in a question: the word Article, a reference with a section
    letter, or the number of one of the `cited` references."""
    found = re.findall(rf"(?i:\barticles?\b)|{_ART}\s*\d+|\b{_SECTION}", text)
    for ref in cited:
        number = re.search(r"\d+(?:\.\d+)+", ref)
        if number:
            pattern = rf"(?<![\w.:]){re.escape(number[0])}(?!\.?\d|\s*{_UNIT})"
            found += re.findall(pattern, text)
    return found


@dataclass(frozen=True, order=True)
class Version:
    """An article in the text that came into force on `start`."""

    code: str
    ref: str
    start: date


@dataclass(frozen=True)
class GoldenQuestion:
    decision_id: int
    event_date: date
    text: str
    expected: tuple[Version, ...]


@dataclass(frozen=True)
class CitedDecision:
    decision_id: int
    event_date: date
    fact: str | None
    reason: str | None


@dataclass(frozen=True)
class Citation:
    decision_id: int
    resolution: str
    version: Version | None  # None when it is unresolved
    end: date | None = None  # last day in force; None while it is


def build_golden(
    decisions: Iterable[CitedDecision], citations: Iterable[Citation]
) -> list[GoldenQuestion]:
    """The questions, by decision id. One doubtful citation leaves out its whole decision:
    ignoring it would count a right answer as wrong."""
    cited = defaultdict(list)
    for citation in citations:
        cited[citation.decision_id].append(citation)
    questions = []
    for decision in sorted(decisions, key=lambda d: d.decision_id):
        own = cited[decision.decision_id]
        if not own or any(citation.resolution != EXACT for citation in own):
            continue
        for citation in own:
            _check_in_force(decision, citation)
        text = question_text(decision.fact, decision.reason)
        if left := references_left(text, (citation.version.ref for citation in own)):
            raise ValueError(f"The question of decision {decision.decision_id} still has {left}")
        if text:
            expected = tuple(sorted({citation.version for citation in own}))
            questions.append(
                GoldenQuestion(decision.decision_id, decision.event_date, text, expected)
            )
    return questions


def _check_in_force(decision: CitedDecision, citation: Citation) -> None:
    version, day = citation.version, decision.event_date
    if version.start > day or (citation.end and citation.end < day):
        raise ValueError(
            f"{version.code} {version.ref} from {version.start} was not in force on {day}, "
            f"the date of decision {decision.decision_id}: resolve the citations again"
        )


def read_versions(conn) -> dict[int, Version]:
    """Every article version by its `article_id`, without the text."""
    rows = conn.execute("select article_id, code, ref, in_force_from from v_articles")
    return {article_id: Version(*values) for article_id, *values in rows}


def read_golden(conn) -> list[GoldenQuestion]:
    decisions = conn.execute("select decision_id, event_date, fact, reason from v_decisions")
    citations = conn.execute(
        """select c.decision_id, c.resolution, a.code, a.ref, a.in_force_from, a.in_force_to
           from v_decision_citations c left join v_articles a using (article_id)"""
    )
    return build_golden(
        [CitedDecision(*row) for row in decisions.fetchall()],
        [
            Citation(decision_id, resolution, Version(code, ref, start) if code else None, end)
            for decision_id, resolution, code, ref, start, end in citations.fetchall()
        ],
    )
