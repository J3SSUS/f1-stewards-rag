"""The committed files of the evaluation sets, in `eval/` (spec 05).

They have ids and expected answers, never the text of a question, which belongs to the FIA. A run
builds the questions again from the database and `check` compares them with the files: if a new
parse or ingestion changed one, the run stops instead of measuring something else.
"""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from src.common.config import ROOT
from src.eval.golden import GoldenQuestion, read_golden
from src.eval.precedents import PrecedentQuestion, read_precedents
from src.eval.split import (
    SEED,
    Period,
    golden_candidates,
    precedent_candidates,
    sample,
    split_of,
    without_repeated,
)

EVAL_DIR = ROOT / "eval"
GOLDEN, PRECEDENTS, SAMPLE = "golden.jsonl", "precedents.jsonl", "long_context_sample.json"
SEASON = 2026  # of long context


@dataclass(frozen=True)
class EvalSets:
    golden: list[GoldenQuestion]
    precedents: list[PrecedentQuestion]
    sample: dict[str, list[int]]  # the questions of long context, by set


def read_sets(conn, held_out_from: date, issues: Iterable[str], questions_per_set: int) -> EvalSets:
    """Build both sets and the sample from the database."""
    golden = without_repeated(read_golden(conn))
    precedents = without_repeated(read_precedents(conn))
    season_ids = {
        decision_id
        for (decision_id,) in conn.execute(
            "select decision_id from v_decisions where season = %s", (SEASON,)
        )
    }
    ids = {
        "golden": golden_candidates(golden, held_out_from, read_periods(conn, list(issues))),
        "precedents": precedent_candidates(precedents, held_out_from, season_ids),
    }
    return EvalSets(
        golden, precedents, {name: sample(own, questions_per_set) for name, own in ids.items()}
    )


def read_periods(conn, issues: list[str]) -> list[Period]:
    """When each issue of Section B was in force."""
    rows = conn.execute(
        """select issue_no, effective_from, effective_to from regulation_issues
           where code = 'F1_REGULATIONS' and section = 'B' and season = %s
             and issue_no = any(%s)""",
        (SEASON, issues),
    ).fetchall()
    if missing := set(issues) - {issue_no for issue_no, _, _ in rows}:
        raise SystemExit(f"Section B {SEASON} has no issue {', '.join(sorted(missing))}")
    return [Period(start, end) for _, start, end in rows]


def question_sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def render(sets: EvalSets, held_out_from: date) -> dict[str, str]:
    """The content of each file."""

    def common(question: GoldenQuestion | PrecedentQuestion) -> dict:
        return {
            "decision_id": question.decision_id,
            "split": split_of(question.event_date, held_out_from),
            "question_sha256": question_sha256(question.text),
        }

    golden = [
        {
            **common(question),
            "expected": [
                {"code": v.code, "ref": v.ref, "from": v.start.isoformat()}
                for v in question.expected
            ],
        }
        for question in sets.golden
    ]
    precedents = [
        {**common(question), "relevant": list(question.relevant)} for question in sets.precedents
    ]
    return {
        GOLDEN: _lines(golden),
        PRECEDENTS: _lines(precedents),
        SAMPLE: json.dumps({"seed": SEED, **sets.sample}) + "\n",
    }


def _lines(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def write(files: dict[str, str], directory: Path = EVAL_DIR) -> list[str]:
    """Write the files that are different, and return their names."""
    changed = changed_files(files, directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name in changed:
        (directory / name).write_text(files[name], encoding="utf-8")
    return changed


def check(files: dict[str, str], directory: Path = EVAL_DIR) -> None:
    """Stop if the database no longer gives the sets of the files."""
    if changed := changed_files(files, directory):
        raise SystemExit(
            f"The questions or answers of {', '.join(changed)} are not the ones of the database. "
            "Run `uv run python -m src.eval.run sets` and review the change in git"
        )


def changed_files(files: dict[str, str], directory: Path) -> list[str]:
    return [
        name
        for name, content in files.items()
        if not (directory / name).is_file()
        or (directory / name).read_text(encoding="utf-8") != content
    ]
