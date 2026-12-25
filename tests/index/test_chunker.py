import pytest

from src.index.chunker import oversized, split_text

SENTENCE = "The driver must stop at the end of the pit lane."


def _paragraphs(count):
    return "\n".join(f"{number}) {SENTENCE}" for number in range(count))


def test_a_text_at_the_limit_is_one_chunk():
    text = f"{SENTENCE}\n".ljust(1999, "X") + "."
    assert len(text) == 2000
    assert split_text(text, 2000) == [text]


def test_one_character_over_the_limit_is_cut():
    text = f"{SENTENCE}\n".ljust(2000, "X") + "."
    assert len(split_text(text, 2000)) == 2


def test_an_empty_text_is_one_empty_chunk():
    assert split_text("", 2000) == [""]


@pytest.mark.parametrize("limit", [60, 200, 777, 2000])
def test_joining_the_chunks_gives_back_the_text(limit):
    text = _paragraphs(100)
    parts = split_text(text, limit)
    assert len(parts) > 1
    assert "\n".join(parts) == text
    assert oversized(parts, limit) == []


def test_the_cut_is_the_last_possible_one_before_the_limit():
    text = "One.\nTwo.\nThree.\nFour."
    assert split_text(text, 16) == ["One.\nTwo.\nThree.", "Four."]
    assert split_text(text, 15) == ["One.\nTwo.", "Three.\nFour."]


def test_no_chunk_ends_in_the_middle_of_a_sentence():
    text = "The first rule applies.\nThe second rule is longer and\ncontinues here.\nThe end."
    assert split_text(text, 60) == [
        "The first rule applies.",
        "The second rule is longer and\ncontinues here.\nThe end.",
    ]


def test_a_list_item_that_ends_in_a_semicolon_can_be_cut():
    text = "Penalties:\na) a time penalty;\nb) a drive-through penalty;\nor a reprimand."
    assert split_text(text, 40) == [
        "Penalties:\na) a time penalty;",
        "b) a drive-through penalty;",
        "or a reprimand.",
    ]


@pytest.mark.parametrize(
    ("line", "following"),
    [
        ("It may be for part of a Competition (e.g.", "heat, final or practice)."),
        ("As stated in Art.", "12 of the Code."),
        ("Homologated in Technical List No.", "74 of the FIA."),
        ("During any pause in process ii.", "above, the team must stop."),
        ("b.", "Double waved yellow flag."),
        ("2.1.", "Double waved yellow flag."),
    ],
)
def test_a_full_stop_inside_a_sentence_is_not_a_cut(line, following):
    text = f"First sentence.\n{line}\n{following}"
    limit = len(f"First sentence.\n{line}")
    assert split_text(text, limit)[0] == "First sentence."


@pytest.mark.parametrize("item", ["b. Second item.", "iv) Fourth item.", "o\nA gearbox."])
def test_a_list_item_in_lower_case_starts_a_chunk(item):
    assert split_text(f"First item.\n{item}", 20) == ["First item.", item]


def test_without_a_place_to_cut_the_chunk_runs_to_the_next_one():
    long = "word " * 10 + "\nword."
    parts = split_text(f"{long}\nNext one.\nLast one.", 20)
    assert parts == [long, "Next one.\nLast one."]
    assert oversized(parts, 20) == [0]


def test_a_text_with_no_place_to_cut_is_whole_and_reported():
    text = "\n".join(["words without a full stop"] * 10)
    parts = split_text(text, 50)
    assert parts == [text]
    assert oversized(parts, 50) == [0]
