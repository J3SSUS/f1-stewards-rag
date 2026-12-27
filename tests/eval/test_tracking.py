"""MLflow with a local database in a temporary folder: no server and no network."""

import json
import socket

import pytest

from src.eval.evaluate import Scored
from src.eval.run import GOLDEN, PRECEDENTS, records
from src.eval.tracking import (
    EXPERIMENT,
    Record,
    Setup,
    check_server,
    log,
    metrics,
    parameters,
    percentile,
)
from src.index.config import load_index_config

ROWS = [
    Scored(8, 2025, (("ISC", "Article 1"),), {"mrr_at_10": 1.0}, ((3, 4), ())),
    Scored(9, 2026, (("ISC", "Article 2"),), {"mrr_at_10": 0.0}, ((5,),)),
]
SETUP = Setup("naive_rag", "golden", "tuning", chunking="fixed", chunk_chars=2000, chunk_overlap=0)
RECORD = Record(SETUP, ROWS, latencies_ms=[30, 10, 20, 40], tokens={"input": 7}, usd=0.5)


def test_percentiles():
    assert percentile([30, 10, 20, 40], 0.5) == 20
    assert percentile([30, 10, 20, 40], 0.95) == 40
    assert percentile(list(range(1, 101)), 0.95) == 95
    assert percentile([5], 0.5) == 5


def test_parameters():
    found = parameters(RECORD, "abc", True)
    assert found == {
        "system": "naive_rag", "set": "golden", "split": "tuning", "questions": "2",
        "chunking": "fixed", "chunk_chars": "2000", "chunk_overlap": "0",
        "embedding_model": "none", "llm": "none", "prompt_version": "none",
        "git_commit": "abc", "git_dirty": "True",
    }  # fmt: skip


def test_metrics():
    found = metrics(RECORD)
    assert found["per_question/mrr_at_10"] == found["per_article/mrr_at_10"] == 0.5
    assert (found["per_question/mrr_at_10_low"], found["per_question/mrr_at_10_high"]) == (0, 1)
    assert (found["season_2025/mrr_at_10"], found["season_2026/mrr_at_10"]) == (1, 0)
    assert (found["latency_ms_p50"], found["latency_ms_p95"]) == (20, 40)
    assert (found["tokens_input"], found["cost_usd"]) == (7, 0.5)
    without = metrics(Record(SETUP, ROWS))
    assert not {"latency_ms_p50", "tokens_input", "cost_usd"} & set(without)


def test_the_records_of_the_comparison():
    index = load_index_config()
    names = ("fixed", "fixed_overlap", "structure")
    found = records({name: {GOLDEN: ROWS, PRECEDENTS: ROWS} for name in names}, index)
    assert [(r.setup.chunking, r.setup.set_name) for r in found] == [
        (name, set_name) for name in names for set_name in (GOLDEN, PRECEDENTS)
    ]
    assert [r.setup.chunk_overlap for r in found[::2]] == [0, 300, 0]
    assert {r.setup.split for r in found} == {"tuning"}


def test_a_server_that_is_down_stops_the_run():
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))  # taken, but nobody listens
        with pytest.raises(SystemExit, match="docker compose up"):
            check_server(f"http://127.0.0.1:{free.getsockname()[1]}")
    check_server("sqlite:///mlflow.db")


def test_a_run_is_logged_without_any_text(tmp_path):
    mlflow = pytest.importorskip("mlflow")
    uri, artifacts = f"sqlite:///{tmp_path}/mlflow.db", tmp_path / "artifacts"
    first, second = log([RECORD, Record(SETUP, ROWS[:1])], uri, artifacts.as_uri())
    client = mlflow.MlflowClient(tracking_uri=uri)
    run = client.get_run(first)
    assert run.info.status == "FINISHED"
    assert run.info.run_name == "naive_rag fixed golden"
    assert run.data.params["questions"] == "2"
    assert len(run.data.params["git_commit"]) == 40
    assert run.data.metrics == pytest.approx(metrics(RECORD))
    assert client.get_run(second).data.params["questions"] == "1"
    # a second call uses the same experiment
    log([RECORD], uri)
    [experiment] = [e for e in client.search_experiments() if e.name == EXPERIMENT]
    assert len(client.search_runs([experiment.experiment_id])) == 3

    [path] = (artifacts / first).rglob("questions.json")
    logged = json.loads(path.read_text())
    assert logged[0] == {
        "decision_id": 8, "season": 2025, "articles": [["ISC", "Article 1"]],
        "values": {"mrr_at_10": 1.0}, "results": [[3, 4], []],
    }  # fmt: skip
    assert [p.name for p in (artifacts / first).rglob("*") if p.is_file()] == ["questions.json"]
