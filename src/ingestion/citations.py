"""`(code, ref)` pairs from the `Infringement` field (or `Offence`), spec 02, table of citations.

The field is cut into clauses at `and` before a new citation ("... Sporting Code and Article 33.3
of the ..."). Inside a clause, each article takes the code named next to it (spec 03): the one
that follows it ("Article 33.3 of the Sporting Regulations, Article 12.2.1 i) of the ISC"), or the
one written right before it ("Event Notes Art 18.1", "Sporting Code Appendix L ..."). A clause that
names no code takes the first one of the next clause that does ("Article 28.2 and 40.9" stays in
one clause). An article with a section letter (`B1.8.4`) is one of the F1 Regulations even if the
field calls them Sporting Regulations. Every reference is written by
`src.common.refs.canonical`. An article of a code outside the list (technical or financial
regulations, event notes, a section of the F1 Regulations other than A and B), or a clause whose
reference cannot be read, is not a citation: it is returned as unsupported, for the report.

`_normalise` first gives the shortened forms their full wording, so that the rules above read them
(spec 05): "B8.2.2 (read with B8.2.3), B3.5.3", "B8.2.2 a) and b)", "Article 2 c) and 12.2.1 i)".
An article of the F1 Regulations without its section letter is one of Section B.
"""

import re
from dataclasses import dataclass, field

from src.common import refs

_CODES = [  # first match wins: "Sporting Regulations" before "Regulations"
    (refs.ISC, r"International\s+Sporting\s+Code|\bISC\b"),
    (None, r"Technical\s+Regulations|Financial\s+Regulations|Event\s+Notes?|Competition\s+Notes?"),
    (refs.F1_SPORTING_REGULATIONS, r"Sporting\s+Reg(?:ulations?|ualtions)\b"),
    (refs.F1_REGULATIONS, r"(?:Formula\s+One|F1)\s+Regulations|\bSection\s+[AB]\b"),
    (refs.GUIDELINES, r"Guidelines"),
]
_CLAUSE_BREAK = re.compile(r"\s+and\s+(?=non-|Breach\b|Articles?\b|Appendix\b)", re.I)
_LEAD = re.compile(r"^\s*(?:Breach\s+of|non-\s*compliance\s+with)\s+", re.I)
# "Breach of 40.9 of the ..." (Australia 2024 doc 43): the word Article is missing
_BARE_NUMBER = re.compile(r"\b(Breach\s+of|compliance\s+with)\s+(?=[A-F]?\d+\.\d)", re.I)
# "(read with B8.2.3)", "read in conjunction with 30.5": one more cited article
_READ_WITH = re.compile(
    r"\s*(?P<open>\()?\s*(?i:read\s+(?:in\s+conjunction\s+)?|in\s+conjunction\s+)with\s+"
    rf"(?P<article>(?=[A-F]?\d+\.\d){refs.ARTICLE})(?(open)\s*\))"
)
_LOOSE_SECTION = re.compile(r"\b([A-F])\s+(?=\d+\.\d)")  # "Article B 1.8.4b"
# "B8.2.2 a) and b) and f)", "B8.2.2 d) and e)": each letter is an article
_LETTERS = re.compile(r"([A-F]?\d+(?:\.\d+)+)(\s*[a-z]\)(?:\s*(?:,|&|and)\s*[a-z]\))+)")
_BARE_SECTION = re.compile(r"(?<![\w.])(?=[A-F]\d+\.\d)")
_SECTION_A = re.compile(r"\bSection\s+A\b", re.I)
_AFTER_ART = re.compile(rf"{refs.ART_WORD}\s*$")
# "Appendix L, Ch IV, Article 2 c) and 12.2.1 i)": three levels are never of an appendix list
_AFTER_APPENDIX = re.compile(
    rf"({refs.ISC_APPENDIX_FIRST.pattern}\s*(?:and|&|,)\s+)(?=\d+\.\d+\.\d+)"
)
_LIST = re.compile(rf"{refs.ART_WORD}\s*({refs.ARTICLE}(?:\s*(?:,|&|and)\s*{refs.ARTICLE})*)")
_ONE = re.compile(refs.ARTICLE)
# between a code and an article of it: "Event Notes Art 18.1", "Sporting Code Appendix L ..."
_ADJACENT = re.compile(rf"\s*(?:{refs.ART_WORD}\s*)?")


@dataclass
class Citations:
    citations: list[tuple[str, str]] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)


@dataclass
class _Span:
    start: int
    end: int
    value: str | None  # the code of a mention (None: outside the list), the text of an article


def _mentions(clause: str) -> list[_Span]:
    """The codes named in a clause, in order."""
    found = [
        _Span(*m.span(), code)
        for code, pattern in _CODES
        for m in re.finditer(pattern, clause, re.I)
    ]
    return sorted(found, key=lambda span: span.start)


def _articles(clause: str, isc: bool) -> tuple[list[_Span], list[_Span]]:
    """The references of a clause: those to an ISC appendix, and the plain articles."""
    appendices: list[_Span] = []
    if isc:
        for pattern in (refs.ISC_APPENDIX_FIRST, refs.ISC_ARTICLE_FIRST):
            for m in pattern.finditer(clause):
                if not any(a.start < m.end() and m.start() < a.end for a in appendices):
                    appendices.append(_Span(*m.span(), m.group(0)))
    plain = [
        _Span(m.start(1) + one.start(), m.start(1) + one.end(), "Article " + one.group(0))
        for m in _LIST.finditer(clause)
        if not any(a.start < m.end() and m.start() < a.end for a in appendices)
        for one in _ONE.finditer(m.group(1))
    ]
    return appendices, plain


def _mention_of(
    article: _Span, articles: list[_Span], mentions: list[_Span], clause: str
) -> _Span | None:
    """The code mention an article belongs to, None if the clause names no code."""
    after = next((m for m in mentions if m.start >= article.end), None)
    before = next((m for m in reversed(mentions) if m.end <= article.start), None)
    shared = after and any(article.end <= a.start < after.start for a in articles)
    if (
        before
        and (after is None or shared)
        and _ADJACENT.fullmatch(clause, before.end, article.start)
    ):
        return before
    return after or before


def _clean(text: str) -> str:
    return _LEAD.sub("", text).replace("’", "'").strip().rstrip(".")


def _parse_clause(clause: str, inherited: _Span | None, result: Citations) -> None:
    mentions = _mentions(clause)
    named = {m.value for m in mentions} or ({inherited.value} if inherited else set())
    if named == {refs.GUIDELINES}:
        ref = refs.canonical(refs.GUIDELINES, re.sub(r"\s*\.$", "", _LEAD.sub("", clause)))
        result.citations.append((refs.GUIDELINES, ref))
        return
    appendices, plain = _articles(clause, refs.ISC in named)
    articles = sorted(appendices + plain, key=lambda span: span.start)
    found: list[tuple[str, str]] = []
    left_out: list[str] = []
    for article in articles:
        mention = _mention_of(article, articles, mentions, clause) or inherited
        code = refs.ISC if article in appendices else mention and mention.value
        ref = refs.canonical(code, article.value) if code else ""
        if code == refs.F1_SPORTING_REGULATIONS and ref[0].isalpha():
            code = refs.F1_REGULATIONS  # `B1.8.4 a) of the ... Sporting Regulations`, in 2026
        if (
            code == refs.F1_REGULATIONS
            and re.match(r"\d+\.", ref)
            and not _SECTION_A.search(clause)
        ):
            ref = "B" + ref  # "Article 1.8.5 of the F1 Regulations"
        if not code or (code == refs.F1_REGULATIONS and ref[0] not in "AB"):
            # only Sections A and B are the F1_REGULATIONS code: C9.3 is technical
            ends = [article, mention] if mention in mentions else [article]
            left_out.append(clause[min(s.start for s in ends) : max(s.end for s in ends)])
        else:
            found.append((code, ref))
    result.citations += found
    if found:
        result.unsupported += [_clean(text) for text in left_out]
    elif named or articles:
        result.unsupported.append(_clean(clause))


def _normalise(infringement: str) -> str:
    text = " ".join(infringement.split()).replace("and/or", "and")
    text = _BARE_NUMBER.sub(r"\1 Article ", text)
    text = _LOOSE_SECTION.sub(r"\1", text)
    text = _READ_WITH.sub(r", \g<article>", text)
    text = _LETTERS.sub(
        lambda m: ", ".join(f"{m[1]} {letter})" for letter in re.findall(r"([a-z])\)", m[2])), text
    )
    text = _AFTER_APPENDIX.sub(lambda m: m[1] + "Article ", text)
    return _BARE_SECTION.sub(
        lambda m: "" if _AFTER_ART.search(text, 0, m.start()) else "Article ", text
    )


def parse_citations(infringement: str) -> Citations:
    text = _normalise(infringement)
    clauses = [c for c in _CLAUSE_BREAK.split(text) if c.strip()]
    firsts = [next(iter(_mentions(clause)), None) for clause in clauses]
    result = Citations()
    for i, clause in enumerate(clauses):
        inherited = next((first for first in firsts[i + 1 :] if first), None)
        _parse_clause(clause, inherited, result)
    result.citations = list(dict.fromkeys(result.citations))
    return result
