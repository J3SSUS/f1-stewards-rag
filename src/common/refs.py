"""The canonical spelling of an article reference, one per code (DECISIONS 2026-12-17).

Citations of decisions (E3) and article headings of the regulations (E4) both go through
`canonical`, so `(code, ref)` meets on the same key without fuzzy matching.

- F1 codes are compact: `34.14 a)`, `34.14(a)` and `34.14a` are `34.14a`; `B1.9.6 b) iii)` is
  `B1.9.6b.iii`, the spelling the 2026 documents already use.
- The ISC follows the citation contract: `Appendix L, Chapter IV, Article 2 d)`,
  `Appendix H, Article 2.5.5 b)`, `Article 12.2.1 c)`, whatever the order and abbreviations of the
  source (`Appendix L Ch IV Art 2d`, `Article 2 d) Chapter IV Appendix L`, `Article 12.2.1.l`).
- Guidelines are kept as written, with spaces trimmed.

`f1_heading` reads the number at the start of a heading of the F1 regulations, and `parent` goes
one level up.

`canonical` is idempotent: a canonical reference comes back unchanged.
"""

import re

F1_REGULATIONS = "F1_REGULATIONS"
F1_SPORTING_REGULATIONS = "F1_SPORTING_REGULATIONS"
ISC = "ISC"
GUIDELINES = "GUIDELINES"
CODES = (F1_REGULATIONS, F1_SPORTING_REGULATIONS, ISC, GUIDELINES)

# An article number, then an optional letter (`a`, `a)`, `(a)`, `.a`) and an optional roman
# numeral after the letter (`.iii`, ` iii)`, `(iii)`). A letter is never followed by another
# letter, so the `a` of "and" is not taken.
NUMBER = r"[A-F]?\d+(?:\.\d+)*"  # 2026: a section letter, B1.6.2
LETTER = r"(?:\.?\s*\(?\s*([a-z])\s*\)|\.?\s*([a-z])(?![a-z]))"
ROMAN = r"(?:\.([ivx]+)(?![a-z])|\s*\(?\s*([ivx]+)\s*\))"
ARTICLE = rf"({NUMBER})(?:{LETTER}(?:{ROMAN})?)?"

ART_WORD = r"(?:Articles?|Arts?\.?)"
_CHAPTER = r"(?:Chapter|Chap\.?|Ch\.?|Cpt\.?)"
# Appendix first: "Appendix L, Chapter IV, Article 2 d)", "Appendix H 2.5.4.1.b"
ISC_APPENDIX_FIRST = re.compile(
    rf"Appendix\s+([A-Z])\b[\s,]*(?:{_CHAPTER}\s*([IVX]+)\b[\s,]*)?(?:{ART_WORD}\s*)?{ARTICLE}"
)
# Article first: "Article 2 d) Chapter IV Appendix L", "Art 2.5.4.1 b of Cpt IV of Appendix H"
ISC_ARTICLE_FIRST = re.compile(
    rf"{ART_WORD}\s*{ARTICLE}[\s,]*(?:of\s+)?(?:{_CHAPTER}\s*([IVX]+)\b[\s,]*(?:of\s+)?)?"
    rf"(?:of\s+)?Appendix\s+([A-Z])\b"
)
PLAIN = re.compile(rf"(?:{ART_WORD}\s*)?{ARTICLE}")


# `ARTICLE B4: TITLE` and `B1.6.2 Title` in 2026; `34) TITLE` and `34.14 Text` until 2025, except
# issue 3 of 2022, which is written like those of 2026 without the letter
_HEADINGS = {
    F1_REGULATIONS: re.compile(
        r"(?:ARTICLE\s+([A-F]\d+)\s*:|([A-F]\d+(?:\.\d+){1,2})(?=\s|$))\s*(.*)"
    ),
    F1_SPORTING_REGULATIONS: re.compile(
        r"(?:(?:ARTICLE\s+(?=\d+\s*:))?(\d+)\s*[):]|(\d+(?:\.\d+){1,2})(?=\s|$))\s*(.*)"
    ),
}


def f1_heading(code: str, line: str) -> tuple[str, str] | None:
    """The canonical reference and the rest of a line written like a heading, or None.

    Only the wording is checked: whether the line is a heading also depends on its place."""
    m = _HEADINGS[code].match(line)
    return (canonical(code, m[1] or m[2]), m[3]) if m else None


def _article(number: str, letter: str | None, roman: str | None, compact: bool) -> str:
    if compact:
        return number + (letter or "") + (f".{roman}" if letter and roman else "")
    suffix = f" {letter})" if letter else ""
    return number + suffix + (f" {roman})" if letter and roman else "")


def _isc(ref: str) -> str:
    ref = " ".join(ref.split())
    if m := ISC_APPENDIX_FIRST.search(ref):
        appendix, chapter, number, l1, l2, r1, r2 = m.groups()
    elif m := ISC_ARTICLE_FIRST.search(ref):
        number, l1, l2, r1, r2, chapter, appendix = m.groups()
    elif m := PLAIN.fullmatch(ref.strip(" .,")):
        appendix = chapter = None
        number, l1, l2, r1, r2 = m.groups()
    else:
        raise ValueError(f"Not an ISC reference: {ref!r}")
    parts = [f"Appendix {appendix}"] if appendix else []
    parts += [f"Chapter {chapter}"] if chapter else []
    parts.append("Article " + _article(number, l1 or l2, r1 or r2, compact=False))
    return ", ".join(parts)


def _compact(ref: str) -> str:
    m = PLAIN.fullmatch(" ".join(ref.split()).strip(" .,"))
    if not m:
        raise ValueError(f"Not an article reference: {ref!r}")
    number, l1, l2, r1, r2 = m.groups()
    return _article(number, l1 or l2, r1 or r2, compact=True)


_LAST_LETTER = re.compile(r"(?<=\d)[a-z]$")


def parent(code: str, ref: str) -> str | None:
    """The canonical reference one level above, or None for a whole article: `B1.6.2a` ->
    `B1.6.2`, `Article 12.2.1 c)` -> `Article 12.2.1`. It may not exist in the document."""
    if code == GUIDELINES:
        return None
    if code == ISC and ref.endswith(")"):
        return ref.rpartition(" ")[0]
    if code != ISC and _LAST_LETTER.search(ref):
        return ref[:-1]
    start, space, number = ref.rpartition(" ")
    return f"{start}{space}{number.rpartition('.')[0]}" if "." in number else None


def canonical(code: str, ref: str) -> str:
    """The one spelling of `ref` in `code`. Raises ValueError for a reference it cannot read."""
    if code == ISC:
        return _isc(ref)
    if code in (F1_REGULATIONS, F1_SPORTING_REGULATIONS):
        return _compact(ref)
    if code == GUIDELINES:
        return " ".join(ref.split())
    raise ValueError(f"Unknown code: {code}")
