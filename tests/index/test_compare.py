from dataclasses import replace

from src.index.chunker import Chunk
from src.index.store import StoredChunk, compare

ARTICLE = Chunk(1, None, 0, "Header", "Text.")
SECOND_PART = Chunk(1, None, 1, "Header", "More text.")
DECISION = Chunk(None, 1, 0, "Header", "Text.")  # the same number as the article, another source


def _stored(*chunks):
    return [StoredChunk(100 + index, chunk) for index, chunk in enumerate(chunks)]


def test_equal_chunks_are_no_change():
    chunks = [ARTICLE, SECOND_PART, DECISION]
    changes = compare(chunks, _stored(*chunks))
    assert not changes
    assert len(changes.unchanged) == 3


def test_a_new_chunk_is_added():
    changes = compare([ARTICLE, DECISION], _stored(ARTICLE))
    assert (changes.new, changes.changed, changes.deleted) == ([DECISION], [], [])


def test_another_header_or_text_is_a_change():
    for other in (replace(ARTICLE, context_header="Other"), replace(ARTICLE, text="Other.")):
        stored = _stored(ARTICLE, DECISION)
        changes = compare([other, DECISION], stored)
        assert (changes.new, changes.deleted) == ([], [])
        assert changes.changed == [(stored[0], other)]


def test_a_part_that_no_longer_exists_is_deleted():
    stored = _stored(ARTICLE, SECOND_PART)
    changes = compare([ARTICLE], stored)
    assert changes.deleted == [stored[1]]
    assert changes.unchanged == [stored[0]]
