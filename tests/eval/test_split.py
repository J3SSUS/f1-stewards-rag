import json
from datetime import date

import pytest

from src.eval import sets
from src.eval.config import load_eval_config
from src.eval.golden import GoldenQuestion, Version
from src.eval.precedents import PrecedentQuestion
from src.eval.split import (
    HELD_OUT,
    TUNING,
    Period,
    golden_candidates,
    precedent_candidates,
    sample,
    split_of,
    without_repeated,
)

LIMIT = date(2026, 10, 4)
SUMMER = Period(date(2026, 6, 25), date(2026, 8, 4))


def _golden(decision_id, day=date(2026, 7, 5), text=None, ref="B1.6.2a", code="F1_REGULATIONS"):
    version = Version(code, ref, date(2026, 6, 25))
    return GoldenQuestion(decision_id, day, text or f"Incident {decision_id}.", (version,))


def _precedent(decision_id, relevant, day=date(2026, 7, 5)):
    articles = (("F1_REGULATIONS", "B1.6.2a"),)
    return PrecedentQuestion(decision_id, day, f"Incident {decision_id}.", articles, relevant)


def test_the_limit_is_the_first_held_out_day():
    assert split_of(date(2026, 10, 3), LIMIT) == TUNING
    assert split_of(LIMIT, LIMIT) == HELD_OUT


def test_a_repeated_question_stays_only_in_the_earliest_decision():
    questions = [
        _golden(1, day=date(2026, 11, 1), text="Speeding."),  # a lower id, but later
        _golden(2, day=date(2026, 7, 5), text="Speeding."),
        _golden(3, day=date(2026, 7, 5), text="Speeding."),
        _golden(4),
    ]
    assert [q.decision_id for q in without_repeated(questions)] == [2, 4]


def test_the_sample_does_not_depend_on_the_order_and_barely_on_new_decisions():
    ids = list(range(100))
    first = sample(ids, 20)
    assert len(set(first)) == 20
    assert sample(reversed(ids), 20) == first
    assert len(set(sample([*ids, 100], 20)) - set(first)) <= 1
    assert sample(ids, 5) == first[:5]
    assert sample(ids, 20, seed=1) != first
    assert sorted(sample([1, 2], 20)) == [1, 2]


def test_golden_candidates_can_be_answered_by_one_issue():
    questions = [
        _golden(1),
        _golden(2, day=date(2026, 8, 23)),  # another issue
        _golden(3, day=date(2026, 11, 1)),  # held out
        _golden(4, ref="Article 12.2.1 i)", code="ISC"),
        _golden(5, ref="A1.2"),
    ]
    periods = [SUMMER, Period(LIMIT, None)]
    assert golden_candidates(questions, LIMIT, periods) == [1]


def test_precedent_candidates_have_a_precedent_in_the_season():
    questions = [
        _precedent(1, (2, 90)),
        _precedent(2, (90, 91)),  # only of other seasons
        _precedent(3, (1,), day=date(2026, 11, 1)),  # held out
        _precedent(80, (1,), day=date(2025, 7, 6)),
    ]
    assert precedent_candidates(questions, LIMIT, {1, 2, 3}) == [1]


@pytest.fixture
def files():
    built = sets.EvalSets(
        golden=[_golden(1), _golden(3, day=date(2026, 11, 1))],
        precedents=[_precedent(1, (3, 90))],
        sample={"golden": [1], "precedents": [1]},
    )
    return sets.render(built, LIMIT)


def test_the_files_have_ids_and_answers_but_no_text(files):
    first, second = map(json.loads, files[sets.GOLDEN].splitlines())
    assert first == {
        "decision_id": 1,
        "split": "tuning",
        "question_sha256": sets.question_sha256("Incident 1."),
        "expected": [{"code": "F1_REGULATIONS", "ref": "B1.6.2a", "from": "2026-06-25"}],
    }
    assert second["split"] == "held_out"
    assert json.loads(files[sets.PRECEDENTS])["relevant"] == [3, 90]
    assert json.loads(files[sets.SAMPLE]) == {"seed": 2026, "golden": [1], "precedents": [1]}
    assert not any("Incident" in content for content in files.values())


def test_a_second_write_changes_nothing(files, tmp_path):
    assert set(sets.write(files, tmp_path)) == {sets.GOLDEN, sets.PRECEDENTS, sets.SAMPLE}
    assert sets.write(files, tmp_path) == []
    sets.check(files, tmp_path)


def test_a_question_that_changed_stops_the_run(files, tmp_path):
    sets.write(files, tmp_path)
    changed = {**files, sets.GOLDEN: files[sets.GOLDEN].replace("tuning", "held_out")}
    with pytest.raises(SystemExit, match="golden.jsonl.*sets"):
        sets.check(changed, tmp_path)


def _committed(name):
    lines = (sets.EVAL_DIR / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


@pytest.mark.parametrize("name", [sets.GOLDEN, sets.PRECEDENTS])
def test_the_committed_sets(name):
    rows = _committed(name)
    ids = [row["decision_id"] for row in rows]
    assert ids == sorted(set(ids))
    assert len({row["question_sha256"] for row in rows}) == len(rows)
    assert {row["split"] for row in rows} == {TUNING, HELD_OUT}
    for row in rows:
        assert row.get("expected") or row["relevant"]
        assert row["decision_id"] not in row.get("relevant", [])


def test_the_committed_sample_is_part_of_the_tuning_questions():
    chosen = json.loads((sets.EVAL_DIR / sets.SAMPLE).read_text(encoding="utf-8"))
    for name, file in (("golden", sets.GOLDEN), ("precedents", sets.PRECEDENTS)):
        tuning = {row["decision_id"] for row in _committed(file) if row["split"] == TUNING}
        assert set(chosen[name]) <= tuning
        assert len(chosen[name]) == load_eval_config().long_context.questions_per_set
