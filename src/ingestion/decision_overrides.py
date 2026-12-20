"""Decisions whose document has its fields in the wrong places (`config/decision_overrides.json`).

An entry says, for each field to correct, which field of the document holds its text. The text
itself always comes from the document: an override moves it and never rewrites it.
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from src.common.config import ROOT

OVERRIDES = ROOT / "config" / "decision_overrides.json"

Field = Literal["fact", "infringement", "decision", "reason"]


class DecisionOverride(BaseModel):
    season: int
    event: str
    doc_number: int
    fields: dict[Field, Field]  # field -> the field of the document that holds its text
    reason: str


def load_decision_overrides(path: Path = OVERRIDES) -> list[DecisionOverride]:
    return [DecisionOverride(**item) for item in json.loads(path.read_text("utf-8"))["overrides"]]


def correct_fields(
    fields: dict[str, str],
    season: int,
    event: str,
    doc_number: int,
    overrides: list[DecisionOverride],
) -> dict[str, str]:
    """The fields of one decision after its override, if it has one."""
    for item in overrides:
        if (item.season, item.event, item.doc_number) == (season, event, doc_number):
            return fields | {name: fields[source] for name, source in item.fields.items()}
    return fields
