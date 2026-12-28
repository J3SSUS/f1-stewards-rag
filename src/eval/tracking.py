"""Logs each evaluation run in MLflow, one run per system and set (spec 05).

Only ids, settings and numbers are logged: a `Record` has no field for the text of a question or a
document, which belongs to the FIA.

MLflow is imported when it is used, so the rest of the evaluation works without the `eval` group.
Its usage statistics are turned off.
"""

import os
import socket
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from itertools import batched
from urllib.parse import urlsplit

from src.common.config import ROOT
from src.eval.evaluate import Scored, Summary, by_season, summarise
from src.eval.metrics import Average

EXPERIMENT = "f1-rag-baselines"
NONE = "none"  # a parameter that a system does not have
METRICS_PER_CALL = 500  # the server takes up to 1,000


@dataclass(frozen=True)
class Setup:
    """The parameters of a run."""

    system: str
    set_name: str
    split: str
    chunking: str = NONE
    chunk_chars: int | None = None
    chunk_overlap: int | None = None
    embedding_model: str = NONE
    llm: str = NONE
    prompt_version: str = NONE


@dataclass(frozen=True)
class Record:
    setup: Setup
    rows: Sequence[Scored]
    latencies_ms: Sequence[float] = ()  # one per question
    tokens: Mapping[str, int] | None = None  # by kind, such as input and output
    usd: float | None = None
    extra: Mapping[str, float] | None = None  # metrics of the whole run, by name


def git_state() -> tuple[str, bool]:
    """The commit, and whether there are changes without one."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()

    return git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))


def percentile(values: Sequence[float], share: float) -> float:
    """The smallest value that is not under `share` of them."""
    ordered = sorted(values)
    position = -int(-share * len(ordered) // 1)  # rounded up
    return ordered[max(position, 1) - 1]


def parameters(record: Record, commit: str, dirty: bool) -> dict[str, str]:
    values = asdict(record.setup) | {
        "questions": len(record.rows),
        "git_commit": commit,
        "git_dirty": dirty,
    }
    values["set"] = values.pop("set_name")
    return {name: NONE if value is None else str(value) for name, value in values.items()}


def metrics(record: Record) -> dict[str, float]:
    """`per_question/x` and `per_article/x`, each with its interval in `x_low` and `x_high`, and
    `season_2026/x` per question."""
    found = _named(summarise(record.rows))
    for season, summary in by_season(record.rows).items():
        found |= {
            f"season_{season}/{name}": value.value for name, value in summary.per_question.items()
        }
    if record.latencies_ms:
        found["latency_ms_p50"] = percentile(record.latencies_ms, 0.50)
        found["latency_ms_p95"] = percentile(record.latencies_ms, 0.95)
    for kind, count in (record.tokens or {}).items():
        found[f"tokens_{kind}"] = count
    if record.usd is not None:
        found["cost_usd"] = record.usd
    return found | dict(record.extra or {})


def _named(summary: Summary) -> dict[str, float]:
    found = {}
    for group, averages in (
        ("per_question", summary.per_question),
        ("per_article", summary.per_article),
    ):
        for name, average in averages.items():
            found |= _with_interval(f"{group}/{name}", average)
    return found


def _with_interval(name: str, average: Average) -> dict[str, float]:
    if average.low is None or average.high is None:
        return {name: average.value}
    return {name: average.value, f"{name}_low": average.low, f"{name}_high": average.high}


def check_server(uri: str) -> None:
    """Fail at once if the local server is down, before a run pays for anything."""
    address = urlsplit(uri)
    if address.scheme not in ("http", "https"):
        return
    port = address.port or (443 if address.scheme == "https" else 80)
    try:
        socket.create_connection((address.hostname, port), timeout=3).close()
    except OSError:
        raise SystemExit(
            f"MLflow does not answer at {uri}. Start it with `docker compose up -d mlflow`"
        ) from None


def log(records: Sequence[Record], uri: str, artifacts: str | None = None) -> list[str]:
    """Write one MLflow run per record and return their ids. `artifacts` is where a new
    experiment keeps its files, for the tests: the server has its own place."""
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    from mlflow import MlflowClient
    from mlflow.entities import Metric, Param

    client = MlflowClient(tracking_uri=uri)
    experiment = client.get_experiment_by_name(EXPERIMENT)
    experiment_id = (
        experiment.experiment_id
        if experiment
        else client.create_experiment(EXPERIMENT, artifact_location=artifacts)
    )
    commit, dirty = git_state()
    ids = []
    for record in records:
        setup = record.setup
        name = " ".join(
            part for part in (setup.system, setup.chunking, setup.set_name) if part != NONE
        )
        run = client.create_run(experiment_id, run_name=name)
        run_id, started = run.info.run_id, run.info.start_time
        try:
            params = parameters(record, commit, dirty).items()
            client.log_batch(run_id, params=[Param(*pair) for pair in params])
            for group in batched(metrics(record).items(), METRICS_PER_CALL):
                client.log_batch(
                    run_id, metrics=[Metric(key, value, started, 0) for key, value in group]
                )
            client.log_dict(run_id, [asdict(row) for row in record.rows], "questions.json")
        except BaseException:
            client.set_terminated(run_id, status="FAILED")
            raise
        client.set_terminated(run_id)
        ids.append(run_id)
    return ids
