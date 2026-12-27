"""Chunks of the index written and compared on `db-test`."""

import pytest

from src.index.chunker import build_chunks
from src.index.config import load_index_config
from src.index.store import compare, read_articles, read_chunks, read_decisions, write_chunks
from tests.db.test_retrieval import MODEL, vector

CONFIG = load_index_config()


@pytest.fixture
def build(schema):
    """Compute the chunks, write the differences and return them."""

    def _build():
        chunks = build_chunks(read_articles(schema), read_decisions(schema), CONFIG)
        changes = compare(chunks, read_chunks(schema))
        write_chunks(schema, changes)
        return changes

    return _build


@pytest.fixture
def corpus(insert, article, decision, document):
    """An article cut into three chunks and two decisions."""
    text = "\n".join(f"{number}) Cars must be released safely." for number in range(130))
    second = {**decision, "doc_id": document(81), "doc_number": 81, "fact": "Unsafe release."}
    return {
        "article": insert("articles", **{**article, "text": text}),
        "first": insert("decisions", **decision),
        "second": insert("decisions", **second),
    }


@pytest.fixture
def embed(schema):
    """Give a vector to every chunk without one."""

    def _embed():
        schema.execute(
            """insert into chunk_embeddings (chunk_id, model, embedding)
               select chunk_id, %s, %s from chunks on conflict do nothing""",
            (MODEL, vector(0)),
        )

    return _embed


def _snapshot(conn):
    """Every chunk with its id and whether it has a vector, by source."""
    rows = conn.execute(
        """select article_id, decision_id, chunk_index, chunk_id, context_header,
                  e.chunk_id is not null
           from chunks left join chunk_embeddings e using (chunk_id)"""
    )
    return {tuple(row[:3]): tuple(row[3:]) for row in rows}


def test_a_build_does_not_touch_the_fixed_chunks(schema, insert, build, corpus, embed):
    build()
    values = {"chunking": "fixed", "context_header": ""}
    (issue_id,) = schema.execute("select issue_id from regulation_issues").fetchone()
    of_issue = insert("chunks", issue_id=issue_id, chunk_index=0, text="Cars must", **values)
    insert("chunk_articles", chunk_id=of_issue, article_id=corpus["article"])
    insert("chunks", decision_id=corpus["first"], chunk_index=0, text="Unsafe", **values)
    embed()
    before = schema.execute("select * from chunks order by chunk_id").fetchall()
    changes = build()
    assert not changes
    assert len(changes.unchanged) == 5  # only the ones of `structure`
    assert schema.execute("select * from chunks order by chunk_id").fetchall() == before
    assert schema.execute("select count(*) from chunk_articles").fetchone() == (1,)
    assert schema.execute("select count(*) from chunk_embeddings").fetchone() == (7,)


def test_the_first_build_writes_every_chunk(schema, build, corpus):
    changes = build()
    assert (len(changes.new), len(changes.changed), len(changes.deleted)) == (5, 0, 0)
    parts = schema.execute(
        "select text from chunks where article_id = %s order by chunk_index", (corpus["article"],)
    ).fetchall()
    assert len(parts) == 3
    stored = schema.execute("select text from articles").fetchone()[0]
    assert "\n".join(text for (text,) in parts) == stored
    header = schema.execute(
        "select context_header from chunks where decision_id = %s", (corpus["first"],)
    ).fetchone()[0]
    assert header == (
        "Stewards' decision, Monaco Grand Prix 2026\n"
        "Penalty: 5 second time penalty\n"
        "Outcome: in force"
    )


def test_a_second_build_changes_nothing(schema, build, embed, corpus):
    build()
    embed()
    before = _snapshot(schema)
    changes = build()
    assert not changes
    assert len(changes.unchanged) == 5
    assert _snapshot(schema) == before


def test_a_new_outcome_replaces_only_the_chunk_of_that_decision(
    schema, build, embed, corpus, document
):
    build()
    embed()
    before = _snapshot(schema)
    schema.execute(
        "update decisions set outcome_status = 'rescinded', outcome_doc_id = %s"
        " where decision_id = %s",
        (document(90, kind="right_of_review"), corpus["first"]),
    )
    changes = build()
    assert (len(changes.new), len(changes.changed), len(changes.deleted)) == (0, 1, 0)

    after = _snapshot(schema)
    key = (None, corpus["first"], 0)
    old, new = before.pop(key), after.pop(key)
    assert after == before  # the others keep their id and their vector
    assert new[0] != old[0]
    assert new[1].endswith("Outcome: rescinded")
    assert (old[2], new[2]) == (True, False)  # the old vector went with the old chunk


@pytest.mark.parametrize("reason", ["superseded", "recalled"])
def test_a_document_no_longer_valid_loses_its_chunk(schema, build, embed, corpus, document, reason):
    build()
    embed()
    before = _snapshot(schema)
    doc_id = schema.execute(
        "select doc_id from decisions where decision_id = %s", (corpus["first"],)
    ).fetchone()[0]
    if reason == "superseded":
        newer = document(80, sha256="corrected")
        schema.execute(
            "update source_documents set superseded_by = %s where doc_id = %s", (newer, doc_id)
        )
    else:
        schema.execute(
            "update source_documents set status = 'recalled' where doc_id = %s", (doc_id,)
        )
    changes = build()
    assert (len(changes.new), len(changes.changed), len(changes.deleted)) == (0, 0, 1)
    del before[None, corpus["first"], 0]
    assert _snapshot(schema) == before
    assert schema.execute("select count(*) from chunk_embeddings").fetchone() == (4,)


def test_a_shorter_article_loses_its_last_parts(schema, build, corpus):
    build()
    schema.execute("update articles set text = 'Cars must be released safely.'")
    changes = build()
    assert (len(changes.new), len(changes.changed), len(changes.deleted)) == (0, 1, 2)
    assert not build()


def test_the_fixed_chunks_are_not_touched(schema, insert, build, corpus):
    fixed = insert(
        "chunks",
        article_id=corpus["article"],
        chunking="fixed",
        chunk_index=0,
        context_header="",
        text="Cars must",
    )
    build()
    assert not build()
    assert schema.execute("select chunk_id from chunks where chunking = 'fixed'").fetchall() == [
        (fixed,)
    ]


def test_a_failed_write_leaves_the_index_as_it_was(schema, build, corpus):
    build()
    before = _snapshot(schema)
    schema.execute("update articles set text = 'Shorter.'")
    chunks = build_chunks(read_articles(schema), read_decisions(schema), CONFIG)
    changes = compare(chunks, read_chunks(schema))
    changes.new.append(chunks[0])  # stored twice: the second insert breaks the unique key
    with pytest.raises(Exception, match="duplicate key"):
        write_chunks(schema, changes)
    assert _snapshot(schema) == before
