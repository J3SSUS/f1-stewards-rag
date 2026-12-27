import json
from datetime import date

import pytest
from pydantic import ValidationError

from src.common.config import CONFIG_DIR
from src.eval.config import load_eval_config


def _write(directory, change):
    data = json.loads((CONFIG_DIR / "eval.json").read_text(encoding="utf-8"))
    change(data)
    (directory / "eval.json").write_text(json.dumps(data), encoding="utf-8")


def test_the_committed_file_loads():
    config = load_eval_config()
    assert config.k == (5, 10, 20)
    assert config.main_k == 10
    assert config.token_budget == 2000
    assert config.held_out_from == date(2026, 10, 4)
    assert config.long_context.model == "claude-sonnet-5-6"
    assert config.long_context.issues == ("06", "07", "08")
    assert config.long_context.usd_per_million.cache_read == 0.1
    assert config.long_context.max_usd == 6.0


@pytest.mark.parametrize(
    "change",
    [
        lambda data: data.update(main_K=data.pop("main_k")),
        lambda data: data.update(tokens_budget=1000),  # next to the right key
        lambda data: data["long_context"].update(max_dollars=data["long_context"].pop("max_usd")),
        lambda data: data["long_context"].update(max_eur=1.0),
        lambda data: data["long_context"]["usd_per_million"].update(cached_read=0.1),
    ],
)
def test_a_typo_in_a_key_fails(tmp_path, change):
    _write(tmp_path, change)
    with pytest.raises(ValidationError):
        load_eval_config(tmp_path)


@pytest.mark.parametrize(
    "change",
    [
        lambda data: data.update(main_k=7),  # not one of k
        lambda data: data.update(k=[]),
        lambda data: data["long_context"].update(max_usd=0),
        lambda data: data["long_context"].update(pilot_questions=51),
        lambda data: data["long_context"].update(effort="extreme"),
    ],
)
def test_values_that_make_no_sense_fail(tmp_path, change):
    _write(tmp_path, change)
    with pytest.raises(ValidationError):
        load_eval_config(tmp_path)
