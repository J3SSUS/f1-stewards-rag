"""Which documents to download (by title) and what kind each one is (by title, then by text).

Title buckets (spec 02): `stewards` is downloaded and parsed, `not_stewards` is skipped and listed
in the run report, `neither` is downloaded and its text decides. The stewards' words are checked
first, so "Infringement - Car 10 - Pit lane speeding" is never skipped for "pit lane". The
not-stewards list holds only document types that never come from the stewards (classifications,
grids, notes of the Race Director, technical reports...), built from the titles of real pages.
"""

import re

STEWARDS = "stewards"
NOT_STEWARDS = "not_stewards"
NEITHER = "neither"

_PREFIX = re.compile(r"^\s*(?:Recalled\s*-?\s*)?(?:Doc(?:ument)?\.?\s*\d+\s*-?\s*)?", re.I)

_STEWARDS_WORDS = re.compile(
    r"\b(decisions?|infring\w*|offen[cs]es?|summons|right of review|petition|protests?|appeals?|"
    r"reprimands?|penalt(?:y|ies)|stewards?|deleted lap times?)\b",
    re.I,
)
_NOT_STEWARDS_WORDS = re.compile(
    r"\b(classifications?|starting grid|championship points|entry list|timetable|"
    r"event notes|competition notes|circuit map|pit lane drawing|scrutineering|"
    r"pu elements|power unit information|parts and parameters|parc ferm[eé] issues?|curfew|"
    r"car presentation|procedures?|race director'?s?´?s? (?:notes?|event notes)|"
    r"race director notes?|covers[- ]on time|lap charts?|speed traps?|heat hazard|"
    r"skid wear|weight of car|fuel mass flow|fuel sample|deflection test|survival cell|"
    r"tyre operating procedures|tyre allocation|tyre pressure check|pirelli preview)\b",
    re.I,
)


def strip_prefix(title: str) -> str:
    """`Recalled - DOC 103 - Mercedes - ...` -> `Mercedes - ...`."""
    return _PREFIX.sub("", title).strip()


def title_bucket(title: str) -> str:
    text = strip_prefix(title)
    if _STEWARDS_WORDS.search(text):
        return STEWARDS
    if _NOT_STEWARDS_WORDS.search(text):
        return NOT_STEWARDS
    return NEITHER


# --- kind --------------------------------------------------------------------------------------

DECISION, SUMMONS, REVIEW = "decision", "summons", "right_of_review"
PROTEST, OTHER, UNKNOWN = "protest", "other", "unknown"

_TITLE_RULES = [  # first match wins
    # a title that opens with its kind keeps it: "Decision - Car 47 - Withdrawal" (Saudi Arabia
    # 2022 doc 42), "Summons - Car 11 - Team Radio Communication" (Abu Dhabi 2023 doc 58)
    (SUMMONS, r"^summons\b"),
    (DECISION, r"^(decisions?|infring\w*)\b(?!.*\b(protests?|right of review|petition)\b)"),
    # a Competition Visa lists the "Right of Review Fee": never a review (2026)
    (OTHER, r"\b(information|communication|withdrawal|deposit|visa)\b"),
    (SUMMONS, r"\bsummons\b"),
    (REVIEW, r"\b(right of review|petition)\b"),
    (PROTEST, r"\bprotests?\b"),
    (DECISION, r"\b(decisions?|infring\w*|offen[cs]es?|deleted lap times?|reprimands?)\b"),
]
_REVIEW_TEXT = re.compile(r"right of review|petition (?:for|of) review|article 14\.1", re.I)
_SUMMONS_TEXT = re.compile(r"required to (?:report|attend)[^.]{0,40}\bstewards\b", re.I)
# a report to the stewards (technical delegate, race director): never a decision, whatever its title
_REPORT_TEXT = re.compile(
    r"referring this matter to the Stewards|Technical Delegate.s Report|"
    r"From The FIA Formula 1 Technical Delegate",
    re.I,
)
# free text that decides, even if it mentions a review ("permit a curfew exemption for the team
# representatives involved in the right of review hearing", Miami 2024 doc 5)
_PERMISSION_TEXT = re.compile(r"^\s*The Stewards\s+permit\b", re.M)
_PROTEST_TEXT = re.compile(r"\bprotest (?:was|has been) lodged|\bhaving received a protest\b", re.I)


def has_decision_template(text: str) -> bool:
    """The stewards' decision template: the fixed opening and a `Decision` field."""
    return bool(
        re.search(r"determine\s+the\s+following", text, re.I)
        and re.search(r"^\s*Decision\b(?!\s*\d+\s*:)", text, re.M)  # not "Decision 1:" of a review
    )


def kind_from_title(title: str) -> str | None:
    text = strip_prefix(title)
    for kind, pattern in _TITLE_RULES:
        if re.search(pattern, text, re.I):
            return kind
    return None


def kind_from_text(text: str) -> str:
    if has_decision_template(text):
        return DECISION
    if _REPORT_TEXT.search(text):
        return OTHER
    if _SUMMONS_TEXT.search(text):
        return SUMMONS
    if _REVIEW_TEXT.search(text):
        return REVIEW
    if _PROTEST_TEXT.search(text):
        return PROTEST
    return UNKNOWN


def classify(title: str, text: str | None) -> str:
    """The kind of a document. The title decides when it is specific; a generic `Decision` title
    whose text has no decision template but reads as a review is a review (Monaco 2026 doc 99,
    "Decision - Car 10"). Without a title the text decides, and `unknown` if it cannot."""
    by_title = kind_from_title(title)
    if not text or not text.strip():
        return by_title or UNKNOWN
    if by_title == DECISION and not has_decision_template(text):
        if _REPORT_TEXT.search(text):
            return OTHER  # "Car 6 - Alleged Race suspension infringement" (Monaco 2026 doc 81)
        if _REVIEW_TEXT.search(text) and not _PERMISSION_TEXT.search(text):
            return REVIEW
    return by_title or kind_from_text(text)
