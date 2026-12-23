"""One PDF of a regulation to its texts and articles, with the parser of its code (spec 03).

It also runs the automatic checks. A warning does not stop the load: it goes to the report, and is
fixed or explained by hand.
"""

from dataclasses import dataclass

from src.common import refs
from src.ingestion import layout
from src.ingestion.parsers import guidelines, isc, regulation
from src.ingestion.parsers.regulation import Article
from src.ingestion.text import pdf_text

HEADER = 10  # letters; a shorter header, such as a page number, also appears inside a text


@dataclass(frozen=True)
class IssueText:
    raw: str  # as pypdf returns it
    norm: str  # the clean text the parser reads
    articles: list[Article]
    struck: int  # characters dropped as struck out
    warnings: list[str]


def read_issue(content: bytes, code: str, section: str | None) -> IssueText:
    """Raises ValueError when the parser finds no article or finds one twice."""
    raw = pdf_text(content).raw
    if code == refs.GUIDELINES and section == guidelines.PENALTIES:
        boxes = layout.read_boxes(content)
        parsed = guidelines.parse_penalties(boxes)
        norm = "\n".join(" | ".join(layout.join(cell) for cell in box.cells) for box in boxes)
        return IssueText(raw, norm, parsed.articles, 0, check(code, parsed, []))
    page = layout.read(content, english_column=code == refs.ISC)
    if code == refs.GUIDELINES:
        parsed = guidelines.parse_driving_standards(page)
    elif code == refs.ISC:
        parsed = isc.parse(page, section or isc.CODE)
    else:
        parsed = regulation.parse(page, code)
    warnings = check(code, parsed, page.headers)
    return IssueText(raw, layout.join(page.lines), parsed.articles, page.struck, warnings)


def check(code: str, parsed: regulation.Parsed, headers: list[str]) -> list[str]:
    """The notes of the parser (order and gaps), and the articles that look wrong."""
    warnings = list(parsed.notes)
    known = {article.ref for article in parsed.articles}
    headers = [header for header in headers if len(header) >= HEADER]
    for article in parsed.articles:
        if article.parent_ref and article.parent_ref not in known:
            warnings.append(f"{article.ref}: its parent {article.parent_ref} does not exist")
        if refs.canonical(code, article.ref) != article.ref:
            warnings.append(f"{article.ref}: not a canonical reference")
        for line in article.text.splitlines():
            key = layout.header_key(line)
            # the title of a document is also named inside a sentence: most of the line is header
            if any(header in key and len(header) > 0.7 * len(key) for header in headers):
                warnings.append(f"{article.ref}: a page header is left: {line[:80]}")
    return warnings
