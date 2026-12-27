"""Commands of the evaluation (spec 05).

    uv run python -m src.eval.run sets
    uv run python -m src.eval.run chunking [--yes]

`sets` builds the golden and precedent sets from the database and writes their ids and expected
answers in `eval/`. It calls no paid API and does not write in the database. With the same data it
leaves the files as they are.

`chunking` compares four ways of chunking on the tuning questions, with exact search in this
machine. It prints what is left to embed and its estimated cost, and calls the paid API only with
`--yes`. The vectors stay in `data/eval/`, so a second run, or one that was cut, pays only for what
is missing. With nothing to embed it measures without `--yes`. Each variant and set is a run of the
experiment `f1-rag-baselines` in MLflow, which has to be running.

They connect with `DATABASE_URL`, in read-only mode: the regulation issues are not visible to
`rag_reader`.
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from src.common.config import Settings
from src.eval import chunking, sets, tracking
from src.eval.config import EvalConfig, load_eval_config
from src.eval.evaluate import Scored, by_season, score_golden, score_precedents, show, summarise
from src.eval.golden import Version
from src.eval.split import HELD_OUT, TUNING, split_of
from src.eval.vectors import VectorFile, embed_missing, estimate_tokens
from src.index import store
from src.index.config import IndexConfig, load_index_config
from src.index.embedder import Usage, cost, new_client
from src.ingestion.run import check_url, connect

GOLDEN, PRECEDENTS = "golden", "precedents"
EXACT = "exact_vector_search"  # the system of the comparison: only the chunks change
RESULTS = "chunking.json"


def read_sets(conn, config: EvalConfig) -> sets.EvalSets:
    long_context = config.long_context
    return sets.read_sets(
        conn, config.held_out_from, long_context.issues, long_context.questions_per_set
    )


def run_sets(conn, config: EvalConfig) -> int:
    built = read_sets(conn, config)
    expected_size = config.long_context.questions_per_set
    for name, questions in ((GOLDEN, built.golden), (PRECEDENTS, built.precedents)):
        splits = Counter(split_of(q.event_date, config.held_out_from) for q in questions)
        print(
            f"{name}: {len(questions):,} questions, {splits[TUNING]:,} for tuning and "
            f"{splits[HELD_OUT]:,} held out; {len(built.sample[name])} for long context"
        )
        if len(built.sample[name]) < expected_size:
            print(f"  fewer than the {expected_size} of the configuration")
    changed = sets.write(sets.render(built, config.held_out_from))
    print(f"Written in eval/: {', '.join(changed)}" if changed else "eval/ did not change")
    return 0


@dataclass(frozen=True)
class Material:
    """What the comparison needs from the database."""

    questions: dict[str, list]  # the tuning ones of each set
    versions: Mapping[int, Version]  # by article_id
    variants: dict[str, list[chunking.LocalChunk]]


def read_material(conn, config: EvalConfig, index: IndexConfig) -> Material:
    built = read_sets(conn, config)
    sets.check(sets.render(built, config.held_out_from))
    articles, decisions = store.read_articles(conn), store.read_decisions(conn)
    issues = store.read_issues(conn)

    def tuning(questions: Iterable) -> list:
        return [q for q in questions if split_of(q.event_date, config.held_out_from) == TUNING]

    return Material(
        {GOLDEN: tuning(built.golden), PRECEDENTS: tuning(built.precedents)},
        {a.article_id: Version(a.code, a.ref, a.in_force_from) for a in articles},
        {
            name: chunking.build_variant(name, issues, articles, decisions, index)
            for name in chunking.VARIANTS
        },
    )


def run_chunking(
    material: Material,
    config: EvalConfig,
    index: IndexConfig,
    client_factory,
    yes: bool,
    directory: Path = chunking.DATA_DIR,
    log: Callable[[list[tracking.Record]], object] = lambda records: None,
) -> int:
    """`client_factory` is called only when there is something to embed and `yes` is set. `log`
    gets one record per variant and set."""
    texts = {name: [chunk.text for chunk in own] for name, own in material.variants.items()}
    texts["queries"] = [q.text for questions in material.questions.values() for q in questions]
    files = {name: VectorFile(directory / name, index.embedding) for name in texts}
    for name, chunks in material.variants.items():
        chunking.write_chunks(chunks, directory / name)

    price = index.embedding.usd_per_million_tokens
    total = 0
    for name, own in texts.items():
        missing = files[name].missing(own)
        tokens = estimate_tokens(missing)
        total += tokens
        print(
            f"{name}: {len(own):,} texts, {len(missing):,} to embed, about {tokens:,} tokens, "
            f"{cost(tokens, price):.4f} USD"
        )
    print(f"total: about {total:,} tokens, {cost(total, price):.4f} USD")
    if total and not yes:
        print("Nothing was embedded. Use --yes to call the paid API")
        return 0
    if total:
        _embed(files, texts, client_factory(), price)

    results = {name: measure(name, material, files, config) for name in material.variants}
    print_results(results, material, config)
    path = write_results(results, material, config, index, directory)
    print(f"\nresults: {path}")
    log(records(results, index))
    return 0


def records(
    results: Mapping[str, Mapping[str, Sequence[Scored]]], index: IndexConfig
) -> list[tracking.Record]:
    """Embedding is paid once for every run, so it is not a cost of any of them."""
    found = []
    for name, rows in results.items():
        overlap = chunking.OVERLAP if name == "fixed_overlap" else 0
        for set_name, own in rows.items():
            setup = tracking.Setup(
                system=EXACT,
                set_name=set_name,
                split=TUNING,
                chunking=name,
                chunk_chars=(
                    index.fixed.chars if name in chunking.FIXED else index.max_article_chars
                ),
                chunk_overlap=overlap,
                embedding_model=index.embedding.model,
            )
            found.append(tracking.Record(setup, own))
    return found


def _embed(
    files: Mapping[str, VectorFile], texts: Mapping[str, list[str]], client, price: float
) -> None:
    usage = Usage()
    try:
        for name, own in texts.items():
            embed_missing(files[name], own, client, usage)
            print(f"  {name} done: {usage.tokens:,} tokens so far", flush=True)
    finally:  # what was stored is paid, also if the run stops
        print(
            f"embedded: {usage.chunks:,} texts, {usage.tokens:,} tokens, "
            f"{cost(usage.tokens, price):.4f} USD"
        )


def measure(
    name: str, material: Material, files: Mapping[str, VectorFile], config: EvalConfig
) -> dict[str, list[Scored]]:
    """Every question of both sets on one variant."""
    chunks = material.variants[name]
    of_kind = {GOLDEN: chunking.regulations(chunks), PRECEDENTS: chunking.decisions_of(chunks)}
    rows: dict[str, list[Scored]] = {}
    for set_name, own in of_kind.items():
        search = chunking.ExactSearch(own, files[name])
        questions = material.questions[set_name]
        vectors = files["queries"].matrix([question.text for question in questions])
        rows[set_name] = []
        for question, vector in zip(questions, vectors, strict=True):
            ranking = [chunking.as_retrieved(chunk) for chunk in search.nearest(vector)]
            rows[set_name].append(
                score_golden(question, ranking, material.versions, config)
                if set_name == GOLDEN
                else score_precedents(question, ranking, config)
            )
    return rows


def choosing_metric(config: EvalConfig) -> str:
    return f"strict_recall_in_{config.token_budget}_tokens"


def best_fixed(results: Mapping[str, Mapping[str, Sequence[Scored]]], config: EvalConfig) -> str:
    """The `fixed` with the best `strict` recall for the same amount of text. In a tie, the one
    without overlap, which has fewer chunks."""
    metric = choosing_metric(config)
    return max(
        chunking.FIXED, key=lambda name: summarise(results[name][GOLDEN]).per_question[metric].value
    )


def print_results(
    results: Mapping[str, Mapping[str, Sequence[Scored]]], material: Material, config: EvalConfig
) -> None:
    k = config.main_k
    main = {
        GOLDEN: [
            choosing_metric(config),
            f"any_version_recall_in_{config.token_budget}_tokens",
            f"strict_recall_at_{k}",
            f"any_version_recall_at_{k}",
            f"strict_mrr_at_{k}",
        ],
        PRECEDENTS: [
            f"ndcg_at_{k}",
            f"capped_recall_at_{k}",
            f"mrr_at_{k}",
            f"recall_in_{config.token_budget}_tokens",
        ],
    }
    for set_name, metrics in main.items():
        print(f"\n{set_name}, {len(material.questions[set_name]):,} tuning questions")
        for metric in metrics:
            print(f"  {metric}")
            for name, rows in results.items():
                summary = summarise(rows[set_name])
                print(
                    f"    {name:<20} per question {show(summary.per_question[metric])}"
                    f"   per article {show(summary.per_article[metric])}"
                )
    print(f"\nprecedents, ndcg_at_{k} per season")
    for name, rows in results.items():
        seasons = by_season(rows[PRECEDENTS]).items()
        values = "  ".join(f"{s}: {v.per_question[f'ndcg_at_{k}'].value:.3f}" for s, v in seasons)
        print(f"    {name:<20} {values}")
    print(f"\nbest fixed by {choosing_metric(config)}: {best_fixed(results, config)}")


def write_results(
    results: Mapping[str, Mapping[str, Sequence[Scored]]],
    material: Material,
    config: EvalConfig,
    index: IndexConfig,
    directory: Path,
) -> Path:
    """Metrics and rows by id, without the text of any document."""
    content = {
        "split": TUNING,
        "embedding_model": index.embedding.model,
        "fixed_chars": index.fixed.chars,
        "best_fixed": best_fixed(results, config),
        "variants": {
            name: {
                "chunks": len(material.variants[name]),
                "sets": {
                    set_name: {
                        "summary": asdict(summarise(own)),
                        "per_season": {s: asdict(v) for s, v in by_season(own).items()},
                        "questions": [asdict(row) for row in own],
                    }
                    for set_name, own in rows.items()
                },
            }
            for name, rows in results.items()
        },
    }
    path = directory / "results" / RESULTS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.eval.run")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sets")
    chunking_command = commands.add_parser("chunking")
    chunking_command.add_argument("--yes", action="store_true", help="call the paid API")
    args = parser.parse_args(argv)

    config = load_eval_config()
    settings = Settings()
    settings.require("database_url")
    url = settings.database_url.get_secret_value()
    check_url(url, settings)
    if args.command != "sets":
        tracking.check_server(settings.mlflow_tracking_uri)
    with connect(url) as conn:
        conn.execute("set default_transaction_read_only = on")
        if args.command == "sets":
            return run_sets(conn, config)
        index = load_index_config()
        material = read_material(conn, config, index)

    def client():
        settings.require("openai_api_key")
        return new_client(settings.openai_api_key.get_secret_value())

    def log(records: list[tracking.Record]) -> None:
        ids = tracking.log(records, settings.mlflow_tracking_uri)
        print(f"MLflow: {len(ids)} runs in {tracking.EXPERIMENT}, {settings.mlflow_tracking_uri}")

    return run_chunking(material, config, index, client, args.yes, log=log)


if __name__ == "__main__":
    sys.exit(main())
