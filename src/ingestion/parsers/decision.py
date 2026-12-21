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
- Without `determine the following`, the body starts after the last `Date` and `Time` header, so a
  cover page never reaches a field. Some PDFs give the header after the body: a header followed
  only by the names of the stewards does not start anything.
- Two layouts have no `Decision` field: free text (a request granted, the programme modified,
  "the Stewards determine that"), and lap times cancelled under a double yellow. Their decision
  starts at the sentence that decides. Any other document without the field is a parse failure.
- `Reasoned Decision` (2023) is decision and reason in one text, kept whole as the decision.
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

_HEADER_END = re.compile(
    r"^[^\n]*\bDate\s+\d{1,2} \w+ \d{4}[ \t]*\n\s*Time[ \t]+\d{1,2}:\d{2}[ \t]*$", re.M
)

_SENTENCE_END = re.compile(r"[.:;][ \t]*$", re.M)

# Decisions without a `Decision` field
_FREE_TEXT = re.compile(
    r"^[ \t]*(?:(?:In accordance with|Under the authority of)\b[^\n]*(?:\n[^\n]*){0,3}?"
    r"\b(?:the\s+Stewards|we)\s+(?:hereby\s+)?"
    r"(?:grant|approve|modify|amend|make\s+the\s+following\s+determination)\b"
    r"|The Stewards, having received a request\b[^\n]*(?:\n[^\n]*){0,2}?\bagree\s+to\b"
    r"|The Stewards,\s+with\s+the\s+authority\s+given\s+to\s+them\s+under\b"
    r"|The Stewards,\s+having\s+received\s+a\s+report\b[^\n]*(?:\n[^\n]*){0,6}?\bdecide\s+that\b"
    r"|The Stewards,\s+exercising\s+their\s+authority\b"
    r"|The Stewards\s+(?:permit|grant\s+permission)\b"
    r"|F1\s+Cars?\s+(?:is|are)\s+eligible\s+to\s+start\b)"  # after "determine the following"
    r"|\bthe\s+Stewards\s+grant\s+permission\b"  # inside a sentence (Australia 2026 doc 43)
    r"|\bthe\s+Stewards,?\s+determine\s+that\b"
    r"|^[ \t]*This request is approved\b"  # after "have received a request ... to withdraw"
    r"|\bIn accordance with Article [^,]*,\s+(?:he|she)\s+will\s+be\s+replaced\s+by\b",
    re.M,
)
_REQUEST = re.compile(r"^[ \t]*The Stewards have received a request\b", re.M)
_SIGNATURE = re.compile(r"^[ \t]*The Stewards[ \t]*$", re.M)
_TEAM = re.compile(r"^To The Team Manager,[ \t]*(?:\n[ \t]*)?(?!Date\b)(\S[^\n]*?)[ \t]*$", re.M)
_CAR_IN_TEXT = [  # first match wins
    re.compile(r"\bdriver,\s+(?P<driver>[^,.]+),\s+with\s+the\s+car\s+number\s+(?P<car>\d{1,2})\b"),
    re.compile(r"\bcar\s+(?P<car>\d{1,2}),\s+(?P<driver>[^,.]+?),?\s+to\s", re.I),
    re.compile(r"\bcar\s+(?P<car>\d{1,2})[ \t]+[–-][ \t]+(?P<driver>[^\n]+?)[ \t]*$", re.I | re.M),
    re.compile(r"\b(?:concerning|withdraw)\s+car\s+(?P<car>\d{1,2})\b(?P<driver>)", re.I),
]
# "1. 87 - Ada Example – Example F1 Team" or ".  6 - Ada Example – Example F1 Team"
_ELIGIBLE_CAR = re.compile(
    r"^[ \t]*(?:\d{1,2}\.|\.)?[ \t]*(\d{1,2})[ \t]+-[ \t]+"  # number and car
    r"(\S[^\n–]*?)[ \t]+–[ \t]+(\S[^\n]*?)[ \t]*$",  # driver – team
    re.M,
)
_CANCELLED_LAP_TIMES = re.compile(
    r"^[ \t]*The\s+lap\s+times?\s+set\s+by\b[^.:]*\bwill\s+be\s+(?:deleted|cancelled)\b[^.:]*", re.M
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
    "Reasoned Decision": "decision",
    "Reason": "reason",
    "Note": "note",
}
_LABEL = re.compile(  # "Decision of the Stewards" is a heading of free text, not the field
    r"^[ \t]*("
    + "|".join(re.escape(label) for label in LABELS)
    + r"):?(?=\s|Breach\b)(?! of the Stewards)",
    re.M,  # "InfringementBreach of ...": no space after the label (Azerbaijan 2025 doc 31)
)
# "Decision 1:" and "Decision 2:" (Belgium 2025 doc 49): one field, the first one opens it
_NUMBERED_DECISION = re.compile(r"^([ \t]*Decision)[ \t]+(\d)[ \t]*:", re.M)

# A row of a table of cars: [row number] [place, as "(T1)", "(Pit Entry)" or a number] car,
# then a capitalised name, and a time of day, a lap time or a penalty further on the line.
_CAR_ROW = re.compile(
    r"^\s*(?:\d{1,3}\s+)?(?:\([^()\d]{0,12}\d{0,2}\)\s+|\d{1,2}\s+)?(\d{1,2})\s*[–-]?\s*[A-Z][a-z]"
    r".*(?:\d{1,2}:\d{2}:\d{2}|\d:\d{2}\.\d{3}|second time penalty)"
)
_TABLE_HEADER = re.compile(r"\bDriver\b.*\bCompetitor\b")
# a row without a time, right under the header: "1 47 Ada Example Example F1 Team" (Austria 2022)
_PLAIN_ROW = re.compile(r"^\s*(?:\d{1,3}\s+)?(\d{1,2})\s+[A-Z][a-z]+\s+[A-Z]")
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
    """From `determine the following`, or else the end of the header, to the fixed closing text."""
    headers = [m for m in _HEADER_END.finditer(text) if _SENTENCE_END.search(text, m.end())]
    start = _BODY_START.search(text) or (headers[-1] if headers else None)
    text = text[start.end() :] if start else text
    end = _BODY_END.search(text)
    return text[: end.start()] if end else text


def _split_table(lines: list[str]) -> tuple[list[str], list[Car]]:
    """Take the table of cars out of the body: the remaining lines, and one car per row."""
    rows = [i for i, line in enumerate(lines) if _CAR_ROW.match(line)]
    headers = [i for i, line in enumerate(lines) if _TABLE_HEADER.search(line)]
    plain = not rows and bool(headers)
    if plain:  # the header is whole: nothing above it belongs to the table
        i = headers[0] + 1
        while i < len(lines) and _PLAIN_ROW.match(lines[i]):
            rows.append(i)
            i += 1
    if not rows:
        return lines, []
    start = min([*headers, rows[0]]) if headers else rows[0]
    while (
        not plain
        and start > 0
        and len(lines[start - 1].strip()) < 10
        and not _LABEL.match(lines[start - 1])
    ):
        start -= 1  # a header broken over short lines ("No. Tur" / "n")
    end = rows[-1]
    while end + 1 < len(lines) and _CELL.match(lines[end + 1]):
        end += 1  # cells of the last row broken over lines ("Next Lap" / "1:31.018")
    row = _PLAIN_ROW if plain else _CAR_ROW
    cars = [Car(int(row.match(lines[i]).group(1))) for i in rows]
    kept = [line for i, line in enumerate(lines) if not start <= i <= end]
    return kept, list(dict.fromkeys(cars))  # one car per car number, in order


def _fields(text: str) -> dict[str, str]:
    text = _NUMBERED_DECISION.sub(lambda m: f"{m[1]}:" if m[2] == "1" else "", text)
    parts = _LABEL.split(text)
    found: dict[str, str] = {}
    pairs = list(zip(parts[1::2], parts[2::2], strict=True))
    merged: list[list[str]] = []
    for label, value in pairs:
        # Reason is the last field: a line of its text that starts with a label word ("Time and
        # again...") belongs to it. Only `Note` ends it.
        if merged and merged[-1][0] in ("Reason", "Reasoned Decision") and label != "Note":
            merged[-1][1] += label + value
        elif label == "Competitor" and merged and merged[-1][0] == "Decision":
            merged[-1][1] += f"{label}:{value}"  # "Competitor: Reprimand": who is penalised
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


def _without_decision_field(text: str, parsed: ParsedDocument) -> None:
    """Fill the decision of the two known layouts that have no `Decision` field."""
    content = body(text)
    if parsed.cars and (cancelled := _CANCELLED_LAP_TIMES.search(content)):
        parsed.fields["decision"] = " ".join(cancelled.group(0).split())
        return
    granted = _FREE_TEXT.search(content)
    if not granted:
        return
    decision = _SIGNATURE.split(content[granted.start() :], maxsplit=1)[0]
    parsed.fields = {"decision": " ".join(decision.split())}
    if request := _REQUEST.search(content[: granted.start()]):
        parsed.fields["fact"] = " ".join(content[request.start() : granted.start()].split())
    if eligible := _ELIGIBLE_CAR.findall(decision):  # a list of cars allowed to start (2026)
        parsed.cars = [Car(int(car), driver, team) for car, driver, team in eligible]
        return
    team = _TEAM.search(text)
    competitor = team.group(1) if team else None
    if car := next(filter(None, (p.search(content) for p in _CAR_IN_TEXT)), None):
        driver = " ".join(car["driver"].split()) or None
        parsed.cars = [Car(int(car["car"]), driver, competitor)]
    else:  # addressed to one team, or to all of them (a change of schedule)
        parsed.cars = [Car(None, None, competitor)] if competitor else []


def parse_decision(text: str) -> ParsedDocument:
    parsed = parse_template(text)
    if not parsed.get("decision"):
        _without_decision_field(text, parsed)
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
