"""Reads the sources of the index and writes its chunks: `structure` (spec 04) and `fixed` (05).

`compare` puts the computed chunks next to the stored ones, and `write_chunks` writes only the
differences, in one transaction. A changed chunk is deleted and inserted again: its embeddings go
with it (`on delete cascade`), so a vector always belongs to the stored text.

Decisions come from `v_decisions`, which leaves out recalled and superseded documents: when one
stops being there, its chunks are deleted.

A `fixed` chunk also changes when it covers other article versions, even with the same text.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from psycopg.rows import class_row

from src.index.chunker import Chunk
from src.index.fixed import FixedChunk, Issue
from src.index.headers import ArticleVersion, Decision

CHUNKING = "structure"
FIXED = "fixed"

AnyChunk = Chunk | FixedChunk


@dataclass(frozen=True)
class StoredChunk:
    chunk_id: int
    chunk: AnyChunk


@dataclass
class Changes:
    """`changed` pairs each stored chunk with the one that replaces it."""

    new: list[AnyChunk] = field(default_factory=list)
    changed: list[tuple[StoredChunk, AnyChunk]] = field(default_factory=list)
    deleted: list[StoredChunk] = field(default_factory=list)
    unchanged: list[StoredChunk] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.new or self.changed or self.deleted)


def read_articles(conn) -> list[ArticleVersion]:
    with conn.cursor(row_factory=class_row(ArticleVersion)) as cursor:
        return cursor.execute(
            """select a.article_id, a.code, first_issue.section, a.ref, a.parent_ref, a.title,
                      a.text, first_issue.effective_from as in_force_from,
                      last_issue.effective_to as in_force_to
               from articles a
               join regulation_issues first_issue on first_issue.issue_id = a.valid_from_issue
               join regulation_issues last_issue on last_issue.issue_id = a.valid_to_issue
               order by a.article_id"""
        ).fetchall()


def read_issues(conn, articles: Iterable[ArticleVersion]) -> list[Issue]:
    """Every regulation issue with the versions in force in it. `articles` are the ones of
    `read_articles`: they are several MB, so they are downloaded once."""
    versions = {article.article_id: article for article in articles}
    rows = conn.execute(
        """select issue.issue_id, array_agg(a.article_id)
           from regulation_issues issue
           join regulation_issues first_issue
               on first_issue.code = issue.code
               and first_issue.section is not distinct from issue.section
               and first_issue.effective_from <= issue.effective_from
           join articles a on a.valid_from_issue = first_issue.issue_id
           join regulation_issues last_issue
               on last_issue.issue_id = a.valid_to_issue
               and last_issue.effective_from >= issue.effective_from
           group by issue.issue_id
           order by issue.issue_id"""
    )
    return [Issue(issue_id, tuple(versions[i] for i in sorted(ids))) for issue_id, ids in rows]


def read_decisions(conn) -> list[Decision]:
    with conn.cursor(row_factory=class_row(Decision)) as cursor:
        return cursor.execute(
            """select decision_id, season, event, session, fact, reason, decision, penalty_type,
                      penalty_value, penalty_points, penalty_suspended, outcome_status
               from v_decisions
               order by decision_id"""
        ).fetchall()


def read_chunks(conn) -> list[StoredChunk]:
    rows = conn.execute(
        """select chunk_id, article_id, decision_id, chunk_index, context_header, text
           from chunks where chunking = %s order by chunk_id""",
        (CHUNKING,),
    )
    return [StoredChunk(chunk_id, Chunk(*values)) for chunk_id, *values in rows]


def read_fixed(conn) -> list[StoredChunk]:
    """The stored `fixed` chunks, with their articles in order of id."""
    rows = conn.execute(
        """select chunk_id, issue_id, decision_id, chunk_index, text,
                  array(select article_id from chunk_articles covered
                        where covered.chunk_id = c.chunk_id order by article_id)
           from chunks c where chunking = %s order by chunk_id""",
        (FIXED,),
    )
    return [
        StoredChunk(chunk_id, FixedChunk(*values, tuple(articles)))
        for chunk_id, *values, articles in rows
    ]


def in_stored_order(chunks: Iterable[FixedChunk]) -> list[FixedChunk]:
    """With their articles in order of id, to compare them with `read_fixed`: the table does not
    keep the reading order."""
    return [replace(chunk, article_ids=tuple(sorted(chunk.article_ids))) for chunk in chunks]


def read_pending(conn, model: str) -> list[StoredChunk]:
    """The stored chunks still to embed with `model`: `structure` first, then `fixed`, each in the
    order they were written."""
    missing = without_vector(conn, model)
    return [row for row in [*read_chunks(conn), *read_fixed(conn)] if row.chunk_id in missing]


def without_vector(conn, model: str) -> set[int]:
    """The stored chunks that `model` has not embedded yet."""
    rows = conn.execute(
        """select chunk_id from chunks c
           where not exists (
               select from chunk_embeddings e where e.chunk_id = c.chunk_id and e.model = %s)""",
        (model,),
    )
    return {chunk_id for (chunk_id,) in rows}


def compare(computed: Iterable[AnyChunk], stored: Iterable[StoredChunk]) -> Changes:
    left = {_key(row.chunk): row for row in stored}
    changes = Changes()
    for chunk in computed:
        old = left.pop(_key(chunk), None)
        if old is None:
            changes.new.append(chunk)
        elif old.chunk == chunk:
            changes.unchanged.append(old)
        else:
            changes.changed.append((old, chunk))
    changes.deleted = list(left.values())
    return changes


def _key(chunk: AnyChunk) -> tuple:
    issue_id = chunk.issue_id if isinstance(chunk, FixedChunk) else None
    return chunking_of(chunk), chunk.article_id, chunk.decision_id, issue_id, chunk.chunk_index


def chunking_of(chunk: AnyChunk) -> str:
    return FIXED if isinstance(chunk, FixedChunk) else CHUNKING


def write_chunks(conn, changes: Changes) -> None:
    """Write the differences, all or none."""
    old = [*changes.deleted, *(row for row, _ in changes.changed)]
    new = [*changes.new, *(chunk for _, chunk in changes.changed)]
    with conn.transaction(), conn.cursor() as cursor:
        if old:
            cursor.execute(
                "delete from chunks where chunk_id = any(%s)", ([row.chunk_id for row in old],)
            )
        structure = [chunk for chunk in new if isinstance(chunk, Chunk)]
        if structure:
            cursor.executemany(
                """insert into chunks (article_id, decision_id, chunking, chunk_index,
                                       context_header, text)
                   values (%s, %s, %s, %s, %s, %s)""",
                [
                    (c.article_id, c.decision_id, CHUNKING, c.chunk_index, c.context_header, c.text)
                    for c in structure
                ],
            )
        fixed = [chunk for chunk in new if isinstance(chunk, FixedChunk)]
        if fixed:
            _write_fixed(cursor, fixed)


def _write_fixed(cursor, chunks: list[FixedChunk]) -> None:
    cursor.executemany(
        """insert into chunks (issue_id, decision_id, chunking, chunk_index, context_header, text)
           values (%s, %s, %s, %s, %s, %s)""",
        [
            (c.issue_id, c.decision_id, FIXED, c.chunk_index, c.context_header, c.text)
            for c in chunks
        ],
    )
    pairs = [(c.issue_id, c.chunk_index, article) for c in chunks for article in c.article_ids]
    if pairs:
        cursor.execute(
            """insert into chunk_articles (chunk_id, article_id)
               select c.chunk_id, covered.article_id
               from unnest(%s::bigint[], %s::int[], %s::bigint[])
                   as covered (issue_id, chunk_index, article_id)
               join chunks c on c.issue_id = covered.issue_id
                   and c.chunk_index = covered.chunk_index and c.chunking = %s""",
            (*map(list, zip(*pairs, strict=True)), FIXED),
        )


def write_vectors(conn, model: str, vectors: list[tuple[int, list[float]]]) -> None:
    """Store the vectors of one batch of chunks, all or none."""
    with conn.transaction(), conn.cursor() as cursor:
        cursor.executemany(
            "insert into chunk_embeddings (chunk_id, model, embedding) values (%s, %s, %s)",
            [(chunk_id, model, str(vector)) for chunk_id, vector in vectors],
        )
