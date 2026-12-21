"""Documents a review cites and what it decided (spec 02, links and outcome).

- The cited decisions are the first citation of the text that is not the document's own number
  and not a list of summonses ("summoned (documents 31 and 32)"), with the numbers chained to it:
  "Documents 73 and 75", "documents number 59 (...) and number 66 (...)".
- The cited event is the page's event unless the sentence of the citation names another one
  ("document number 58 from the 2023 Canadian Grand Prix").
- The outcome is `rescinded`, `amended` or `unchanged` when the wording of exactly one of them is
  found, `admission` when none is found but a new element is (a hearing follows), and None (read
  by hand: the report lists it) otherwise.
"""

import re
from dataclasses import dataclass

RESCINDED, AMENDED, UNCHANGED, ADMISSION = "rescinded", "amended", "unchanged", "admission"

_OUTCOMES = {
    RESCINDED: r"\brescind(?:ed)?\b|\bis\s+removed\b|\bneeded\s+to\s+be\s+reversed\b|"
    r"\breverse\s+the\s+(?:previous|original)\s+decision",
    AMENDED: r"\breduced\b|\bamended\b|\breplaced\s+by\b",
    UNCHANGED: r"\breject(?:ed|s)?\b|\bdismiss(?:ed|es)?\b|"
    r"\bno\s+(?:significant|relevant)\b[^.]{0,40}\belement\b",
}
_NEW_ELEMENT = re.compile(
    r"\bthere\s+is\s+(?:a\s+)?significant\s+and\s+relevant\s+new\s+element", re.I
)

_SUMMONED = re.compile(r"summon\w*\s*\([^)]*\)", re.I)
_ITEM = re.compile(r"\(item\s[^)]*\)", re.I)  # "(item 13.6, document 48)" of the event notes
_HEADER = re.compile(r"^.*\bDocument\s+\d+\s*$", re.M)
_CITE = re.compile(r"\bdocuments?\s*(?:numbers?|numbered|no\.?)?\s*(\d{1,3})\b", re.I)
_MORE = re.compile(r"\s*(?:,|&|and)\s*(?:numbers?\s+)?(\d{1,3})\b(?!\.\d)", re.I)
# "documents number 59 (... Article 33.3 ...) and number 66": a parenthesis between the numbers
_AND_NUMBER = re.compile(r"(?:[^.]|\.(?=\d))*?\band\s+number\s+(\d{1,3})\b", re.I)
_SENTENCE_END = re.compile(r"\.(?=\s)")
_EVENT = re.compile(r"\b(?:from|of|at)\s+the\s+\d{4}\s+((?:[A-Z][\w'-]*\s+){1,4}?Grand\s+Prix)")


@dataclass(frozen=True)
class Citation:
    numbers: tuple[int, ...]
    event: str | None  # None: the text names no event


def _clean(text: str, own_number: int | None) -> str:
    text = _HEADER.sub("", _ITEM.sub("", _SUMMONED.sub("", text)))
    if own_number is not None:
        text = re.sub(rf"\bDocument\s+{own_number}\b(?!\s*(?:,|and|&))", "", text)
    return text


def _sentence(text: str, start: int, end: int) -> str:
    before = [m.end() for m in _SENTENCE_END.finditer(text, 0, start)]
    after = _SENTENCE_END.search(text, end)
    return text[(before[-1] if before else 0) : (after.start() if after else len(text))]


def cited_documents(
    text: str, own_number: int | None = None, decision_only: bool = False
) -> Citation | None:
    """The first decision(s) a review, summons or notice cites, with the event if another one.
    With `decision_only`, a citation counts only if its sentence speaks of a decision."""
    text = _clean(text, own_number)
    for match in _CITE.finditer(text):
        number = int(match.group(1))
        if number == own_number:
            continue
        if decision_only and not re.search(
            r"\bdecision", _sentence(text, match.start(), match.end()), re.I
        ):
            continue
        numbers = [number]
        pos = match.end()
        while more := (_MORE.match(text, pos) or _AND_NUMBER.match(text, pos)):
            numbers.append(int(more.group(1)))
            pos = more.end()
        event = _EVENT.search(_sentence(text, match.start(), pos))
        return Citation(
            tuple(dict.fromkeys(numbers)), " ".join(event.group(1).split()) if event else None
        )
    return None


def review_outcome(text: str) -> str | None:
    found = [name for name, rule in _OUTCOMES.items() if re.search(rule, text, re.I)]
    if len(found) == 1:
        return found[0]
    if not found and _NEW_ELEMENT.search(text):
        return ADMISSION
    return None
