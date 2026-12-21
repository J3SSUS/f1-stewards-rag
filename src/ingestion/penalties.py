"""`penalty_type`, `penalty_value`, `penalty_points` and `penalty_suspended` from the `Decision`
field (spec 02, table of penalties).

Every rule that matches is a candidate and the most severe one is the main penalty, so
"10 second stop and go penalty" is `stop_and_go` and not `time_penalty`. Wording that matches no
rule is `other`, and the run report lists it: a new pattern is a test plus a rule.
"""

import re
from dataclasses import dataclass

SEVERITY = (
    "disqualification",
    "pit_lane_start",
    "grid_drop",
    "stop_and_go",
    "drive_through",
    "time_penalty",
    "lap_time_deleted",
    "fine",
    "reprimand",
    "warning",
    "no_further_action",
    "other",
)

_RULES = {
    "disqualification": r"\bdisqualif\w*",
    "pit_lane_start": r"\bstart\w*\s+(?:the\s+\w+\s+)?from\s+(?:the\s+)?pit\s*lane|"
    r"\bpit\s*lane\s+start",
    # not "The grid positions will be determined in accordance with Article 42.4" (a withdrawal)
    "grid_drop": r"\bgrid\s+(?:place|position)(?!s\s+will\s+be\s+determined)|"
    r"\b(?:place|position)s?\s+grid\b|"
    r"\bdrop\s+of\s+\d+\s+grid|\bback\s+of\s+the\s+(?:starting\s+)?grid",
    "stop_and_go": r"\bstop[\s-]+and[\s-]+go\b|\bstop[\s-]*go\b",
    "drive_through": r"\bdrive[\s-]*through\b",
    "time_penalty": r"\bseconds?\s+(?:time\s+)?penalt|\btime\s+penalt|\bseconds?\s+added\b|"
    r"\badded\s+to\s+(?:the\s+)?elapsed",
    "lap_time_deleted": r"\blap\s+times?\b[^.]{0,20}\b(?:deleted|disallowed)|"
    r"\blap\s+times?\s+set\s+by\b[^.]*\b(?:deleted|cancelled)|"
    r"\blap\s+times?\s+of\s+(?:[^.]|\.(?=\d))*?\bdeleted|"
    r"\bdelet\w*\s+of\s+(?:the\s+)?lap\s+times?",
    "fine": r"\bfined?\b|€|\bEUR\b|\beuros?\b",
    "reprimand": r"\breprimand",
    "warning": r"\bwarning\b|\bblack\s+and\s+white\s+flag",
    "no_further_action": r"\bno\s+further\s+action\b|\bno\s+penalty\b",
}

_SECONDS = re.compile(r"(\d+)\s*-?\s*seconds?\b", re.I)
_PLACES = re.compile(
    r"(\d+)\s*-?\s*(?:grid\s+)?(?:place|position)s?\b|drop\s+of\s+(\d+)\s+grid", re.I
)
_EUROS = re.compile(r"(?:€|\bEUR\b)\s*(\d[\d,.]*)|(\d[\d,.]*)\s*(?:€|\bEUR\b|\beuros?\b)", re.I)
# "2 penalty points", but not "12 penalty points will be removed" (a suspension clears them)
_POINTS = re.compile(
    r"(\d+)\s+penalty\s+points?\b(?!\s+(?:will\s+be\s+|are\s+|have\s+been\s+)?removed)", re.I
)
_SUSPENDED = re.compile(r"\bsuspended\b", re.I)
_LICENCE_SUSPENDED = re.compile(r"\blicen[cs]e\b[^.]*\bsuspended\b", re.I)


@dataclass(frozen=True)
class Penalty:
    type: str
    value: int | None = None
    points: int | None = None
    suspended: bool = False


def _number(text: str) -> int:
    return int(re.sub(r"[,.](?=\d{3}\b)", "", text).split(".")[0].replace(",", ""))


def _value(kind: str, text: str) -> int | None:
    if kind in ("time_penalty", "stop_and_go"):
        match = _SECONDS.search(text)
        return int(match.group(1)) if match else None
    if kind == "grid_drop":
        match = _PLACES.search(text)
        return int(match.group(1) or match.group(2)) if match else None
    if kind == "fine":  # the full amount: the first one written
        match = _EUROS.search(text)
        return _number(match.group(1) or match.group(2)) if match else None
    return None


def penalty_type(decision: str) -> str:
    found = {kind for kind, rule in _RULES.items() if re.search(rule, decision, re.I)}
    return next((kind for kind in SEVERITY if kind in found), "other")


def parse_penalty(decision: str) -> Penalty:
    kind = penalty_type(decision)
    points = _POINTS.search(decision)
    return Penalty(
        type=kind,
        value=_value(kind, decision),
        points=int(points.group(1)) if points else None,
        # any part of the penalty suspended; a suspended licence is the penalty itself
        suspended=bool(_SUSPENDED.search(decision) and not _LICENCE_SUSPENDED.search(decision)),
    )
