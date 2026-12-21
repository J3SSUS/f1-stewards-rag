"""`(code, ref)` pairs from the `Infringement` field (or `Offence`), spec 02, table of citations.

The field is cut into clauses at `and` before a new citation ("... Sporting Code and Article 33.3
of the ..."). A clause takes its code from the code named in it, or from the next clause that
names one ("Appendix L Ch IV Art 1, Appendix H 2.5.4.1.b of the FIA International Sporting Code"
is one clause; "Article 28.2 and 40.9" stays in one clause). Every reference of a clause is
written by `src.common.refs.canonical`. A clause of a code outside the list (technical or
financial regulations, event notes, a section of the F1 Regulations other than B), or one whose
reference cannot be read, is not a citation: it is returned as unsupported, for the report.
"""

import re
from dataclasses import dataclass, field

from src.common import refs

_CODES = [  # first match wins: "Sporting Regulations" before "Regulations"
    (refs.ISC, r"International\s+Sporting\s+Code|\bISC\b"),
    (None, r"Technical\s+Regulations|Financial\s+Regulations|Event\s+Notes?|Competition\s+Notes?"),
    (refs.F1_SPORTING_REGULATIONS, r"Sporting\s+Reg(?:ulations?|ualtions)\b"),
    (refs.F1_REGULATIONS, r"(?:Formula\s+One|F1)\s+Regulations|\bSection\s+B\b"),
    (refs.GUIDELINES, r"Guidelines"),
]
_CLAUSE_BREAK = re.compile(r"\s+and\s+(?=non-|Breach\b|Articles?\b|Appendix\b)", re.I)
_LEAD = re.compile(r"^\s*(?:Breach\s+of|non-\s*compliance\s+with)\s+", re.I)
# "Breach of 40.9 of the ..." (Australia 2024 doc 43): the word Article is missing
_BARE_NUMBER = re.compile(r"\b(Breach\s+of|compliance\s+with)\s+(?=[A-F]?\d+\.\d)", re.I)
_LIST = re.compile(rf"{refs.ART_WORD}\s*({refs.ARTICLE}(?:\s*(?:,|&|and)\s*{refs.ARTICLE})*)")
_ONE = re.compile(refs.ARTICLE)


@dataclass
class Citations:
    citations: list[tuple[str, str]] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)


def _code(clause: str) -> str | None | bool:
    """The code named in a clause, None for a code outside the list, False for no code."""
    for code, pattern in _CODES:
        if re.search(pattern, clause, re.I):
            return code
    return False


def _refs(code: str, clause: str) -> list[str]:
    if code == refs.GUIDELINES:
        return [refs.canonical(code, re.sub(r"\s*\.$", "", _LEAD.sub("", clause)))]
    found: list[str] = []
    taken: list[tuple[int, int]] = []
    if code == refs.ISC:
        for pattern in (refs.ISC_APPENDIX_FIRST, refs.ISC_ARTICLE_FIRST):
            for m in pattern.finditer(clause):
                if not any(s < m.end() and m.start() < e for s, e in taken):
                    taken.append(m.span())
                    found.append((m.start(), refs.canonical(code, m.group(0))))
    for m in _LIST.finditer(clause):
        if any(s < m.end() and m.start() < e for s, e in taken):
            continue
        for one in _ONE.finditer(m.group(1)):
            found.append((m.start() + one.start(), refs.canonical(code, "Article " + one.group(0))))
    return list(dict.fromkeys(ref for _, ref in sorted(found)))


def parse_citations(infringement: str) -> Citations:
    text = _BARE_NUMBER.sub(r"\1 Article ", " ".join(infringement.split()))
    clauses = [c for c in _CLAUSE_BREAK.split(text) if c.strip()]
    codes = [_code(clause) for clause in clauses]
    for i in range(len(codes) - 2, -1, -1):  # a clause without a code takes the next one's
        if codes[i] is False:
            codes[i] = codes[i + 1]
    result = Citations()
    for clause, code in zip(clauses, codes, strict=True):
        found = _refs(code, clause) if code else []
        if code == refs.F1_REGULATIONS and any(not ref.startswith("B") for ref in found):
            found = []  # only Section B (sporting) is the F1_REGULATIONS code: C9.3 is technical
        if found:
            result.citations += [
                (code, ref) for ref in found if (code, ref) not in result.citations
            ]
        elif code is not False or _LIST.search(clause):
            text = _LEAD.sub("", clause).replace("’", "'").strip().rstrip(".")
            result.unsupported.append(text)
    return result
