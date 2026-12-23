"""PDF to text. The raw text is kept next to the normalised one (text normalisation contract)."""

import unicodedata
from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader


@dataclass(frozen=True)
class DocumentText:
    raw: str  # as pypdf returns it, pages joined by a newline
    norm: str  # what every parser reads


def normalise(raw: str) -> str:
    """Non-breaking spaces to spaces (no pattern matched without it, DECISIONS 2026-11-13), then
    Unicode NFKC, which also turns ligatures such as `ﬁ` into plain letters."""
    return unicodedata.normalize("NFKC", raw.replace("\xa0", " "))


def first_page_text(content: bytes) -> str:
    return normalise(PdfReader(BytesIO(content)).pages[0].extract_text() or "")


def pdf_text(content: bytes) -> DocumentText:
    reader = PdfReader(BytesIO(content))
    raw = "\n".join(page.extract_text() or "" for page in reader.pages)
    return DocumentText(raw=raw, norm=normalise(raw))
