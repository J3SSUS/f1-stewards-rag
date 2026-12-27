"""Commands of the evaluation (spec 05).

    uv run python -m src.eval.run sets

`sets` builds the golden and precedent sets from the database and writes their ids and expected
answers in `eval/`. It calls no paid API and does not write in the database. With the same data it
leaves the files as they are.

It connects with `DATABASE_URL`, in read-only mode: the dates of the regulation issues are not
visible to `rag_reader`.
"""

import argparse
import sys
from collections import Counter

from src.common.config import Settings
from src.eval import sets
from src.eval.config import EvalConfig, load_eval_config
from src.eval.split import HELD_OUT, TUNING, split_of
from src.ingestion.run import check_url, connect


def run_sets(conn, config: EvalConfig) -> int:
    long_context = config.long_context
    built = sets.read_sets(
        conn, config.held_out_from, long_context.issues, long_context.questions_per_set
    )
    for name, questions in (("golden", built.golden), ("precedents", built.precedents)):
        splits = Counter(split_of(q.event_date, config.held_out_from) for q in questions)
        print(
            f"{name}: {len(questions):,} questions, {splits[TUNING]:,} for tuning and "
            f"{splits[HELD_OUT]:,} held out; {len(built.sample[name])} for long context"
        )
        if len(built.sample[name]) < long_context.questions_per_set:
            print(f"  fewer than the {long_context.questions_per_set} of the configuration")
    changed = sets.write(sets.render(built, config.held_out_from))
    print(f"Written in eval/: {', '.join(changed)}" if changed else "eval/ did not change")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.eval.run")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sets")
    parser.parse_args(argv)

    config = load_eval_config()
    settings = Settings()
    settings.require("database_url")
    url = settings.database_url.get_secret_value()
    check_url(url, settings)
    with connect(url) as conn:
        conn.execute("set default_transaction_read_only = on")
        return run_sets(conn, config)


if __name__ == "__main__":
    sys.exit(main())
