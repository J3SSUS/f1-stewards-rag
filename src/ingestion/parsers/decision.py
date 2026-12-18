"""Header and template fields of stewards' decisions and summons (from the spike, plus every
difference found in E1.3 and in the fixture set).

- Labels (`No / Driver`, `Competitor`, `Time`, `Session`, `Fact`, `Infringement` or `Offence`,
  `Decision`, `Reason`) count only at the start of a line and followed by whitespace. `Reason`
  is the last field, so inside it only `Note` is a label. Some
  documents put the value two lines below its label (Monaco 2026); one writes `Infringment`.
- The body starts after `determine the following` and ends before `Competitors are reminded`, so
  the fixed closing text (ISC Article 15) never reaches a field.
- A table of cars (deleted lap times, penalties after the race) gives one car per row. Its header
  and cell fragments are taken out before the labels are read: a header such as
  `Decision Car Driver Competitor` would otherwise look like the `Decision` field.
- The event never comes from the PDF: its first line is not always the event name.
"""

import re
from dataclasses import dataclass, field

_DOCUMENT = re.compile(r"^\s*(?:From The Stewards\s+)?Document\s+(\d+)\s*$", re.M)
_DATE = re.compile(r"^\s*(?:To .*?\s+)?Date\s+(\d{1,2} \w+ \d{4})\s*$", re.M)
_BODY_START = re.compile(r"determine\s+the\s+following\s*:?", re.I)
_BODY_END = re.compile(
    r"Competitors are reminded|Decisions of the Stewards are taken independently", re.I
)

LABELS = {  # label in the document -> field name
    "No / Driver": "no_driver",
    "Competitor": "competitor",
    "Time": "time",
    "Session": "session",
    "Fact": "fact",
    "Infringement": "infringement",
    "Infringment": "infringement",  # Canada 2023, document 58
    "Offence": "infringement",  # the older name, 2022 to early 2023
    "Decision": "decision",
    "Reason": "reason",
    "Note": "note",
}
_LABEL = re.compile(r"^[ \t]*(" + "|".join(re.escape(label) for label in LABELS) + r")(?=\s)", re.M)

# A row of a table of cars: [row number] [turn, as "(T1)" or a number] car, then a capitalised
# name, and a time of day, a lap time or a penalty further on the line.
_CAR_ROW = re.compile(
    r"^\s*(?:\d{1,3}\s+)?(?:\(T\d+\)\s+|\d{1,2}\s+)?(\d{1,2})\s*[–-]?\s*[A-Z][a-z]"
    r".*(?:\d{1,2}:\d{2}:\d{2}|\d:\d{2}\.\d{3}|second time penalty)"
)
_TABLE_HEADER = re.compile(r"\bDriver\b.*\bCompetitor\b")
_CELL = re.compile(r"^\s*(?:next(?: lap)?|pit|out lap|\d+:\d{2}\.\d{3}|\d{1,3})?\s*$", re.I)
_DRIVER = re.compile(r"^(\d{1,2})\s*[–-]\s*(.+)$")


class ParseError(ValueError):
    """The document has the kind of a decision but not its template."""


@dataclass(frozen=True)
class Car:
    car: int | None
    driver: str | None = None
    competitor: str | None = None


@dataclass
class ParsedDocument:
    doc_number: int | None
    doc_date: str | None
    fields: dict[str, str] = field(default_factory=dict)
    cars: list[Car] = field(default_factory=list)

    def get(self, name: str) -> str | None:
        return self.fields.get(name)


def doc_number(text: str) -> int | None:
    """The number of the header line `Document 41` (not a `Document 45` cited in the body)."""
    match = _DOCUMENT.search(text)
    return int(match.group(1)) if match else None


def body(text: str) -> str:
    """From `determine the following` to the fixed closing text."""
    start = _BODY_START.search(text)
    text = text[start.end() :] if start else text
    end = _BODY_END.search(text)
    return text[: end.start()] if end else text


def _split_table(lines: list[str]) -> tuple[list[str], list[Car]]:
    """Take the table of cars out of the body: the remaining lines, and one car per row."""
    rows = [i for i, line in enumerate(lines) if _CAR_ROW.match(line)]
    headers = [i for i, line in enumerate(lines) if _TABLE_HEADER.search(line)]
    if not rows:
        return lines, []
    start = min([*headers, rows[0]]) if headers else rows[0]
    while start > 0 and len(lines[start - 1].strip()) < 10 and not _LABEL.match(lines[start - 1]):
        start -= 1  # a header broken over short lines ("No. Tur" / "n")
    end = rows[-1]
    while end + 1 < len(lines) and _CELL.match(lines[end + 1]):
        end += 1  # cells of the last row broken over lines ("Next Lap" / "1:31.018")
    cars = [Car(int(_CAR_ROW.match(lines[i]).group(1))) for i in rows]
    kept = [line for i, line in enumerate(lines) if not start <= i <= end]
    return kept, list(dict.fromkeys(cars))  # one car per car number, in order


def _fields(text: str) -> dict[str, str]:
    parts = _LABEL.split(text)
    found: dict[str, str] = {}
    pairs = list(zip(parts[1::2], parts[2::2], strict=True))
    merged: list[list[str]] = []
    for label, value in pairs:
        # Reason is the last field: a line of its text that starts with a label word ("Time and
        # again...") belongs to it. Only `Note` ends it.
        if merged and merged[-1][0] == "Reason" and label != "Note":
            merged[-1][1] += label + value
        else:
            merged.append([label, value])
    for label, value in merged:
        name = LABELS[label]
        value = re.sub(r"(\s*The Stewards)+\s*$", "", " ".join(value.split()))  # page footer
        if name not in found:  # the first occurrence is the field
            found[name] = value
    return found


def _cars(fields: dict[str, str], table: list[Car]) -> list[Car]:
    competitor = fields.get("competitor") or None
    if fields.get("no_driver"):
        match = _DRIVER.match(fields["no_driver"])
        if match:
            return [Car(int(match.group(1)), match.group(2).strip(), competitor)]
        return [Car(None, fields["no_driver"], competitor)]
    if table:
        return table
    if competitor:
        return [Car(None, None, competitor)]  # a decision against a team
    return []


def parse_template(text: str) -> ParsedDocument:
    """Header and fields of a document that uses the stewards' template (decision or summons)."""
    date = _DATE.search(text)
    lines, table = _split_table(body(text).splitlines())
    fields = _fields("\n".join(lines))
    return ParsedDocument(
        doc_number=doc_number(text),
        doc_date=date.group(1) if date else None,
        fields=fields,
        cars=_cars(fields, table),
    )


def parse_decision(text: str) -> ParsedDocument:
    parsed = parse_template(text)
    if not parsed.get("decision"):
        raise ParseError("decision without a Decision field")
    if parsed.doc_number is None:
        raise ParseError("decision without a Document number")
    return parsed


def parse_summons(text: str) -> ParsedDocument:
    """A summons has the header and `No / Driver` and `Reason`, or only free text. It reports
    to a hearing, so its fields come from the whole text, not after `determine the following`."""
    date = _DATE.search(text)
    fields = _fields(_BODY_END.split(text, maxsplit=1)[0])
    return ParsedDocument(
        doc_number(text), date.group(1) if date else None, fields, _cars(fields, [])
    )
