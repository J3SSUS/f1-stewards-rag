import pytest

from src.common.refs import (
    F1_REGULATIONS,
    F1_SPORTING_REGULATIONS,
    GUIDELINES,
    ISC,
    canonical,
    f1_heading,
    parent,
)


@pytest.mark.parametrize(
    ("code", "ref", "expected"),
    [
        # F1 codes: compact
        (F1_SPORTING_REGULATIONS, "34.14 a)", "34.14a"),
        (F1_SPORTING_REGULATIONS, "34.14(a)", "34.14a"),
        (F1_SPORTING_REGULATIONS, "34.14a", "34.14a"),
        (F1_SPORTING_REGULATIONS, "Article 54.4 (c)", "54.4c"),
        (F1_SPORTING_REGULATIONS, "33.3", "33.3"),
        (F1_REGULATIONS, "B1.6.2a", "B1.6.2a"),
        (F1_REGULATIONS, "B1.9.6 b) iii)", "B1.9.6b.iii"),
        (F1_REGULATIONS, "B1.9.6(b)(iii)", "B1.9.6b.iii"),
        (F1_REGULATIONS, "B1.9.6b.iii", "B1.9.6b.iii"),
        # ISC: the citation contract, whatever the order and abbreviations
        (ISC, "Article 2b", "Article 2 b)"),
        (ISC, "Article 2 b)", "Article 2 b)"),
        (ISC, "Article 12.2.1.l", "Article 12.2.1 l)"),
        (ISC, "Appendix L Chapter IV 2 d)", "Appendix L, Chapter IV, Article 2 d)"),
        (ISC, "Appendix L Ch IV Art 1", "Appendix L, Chapter IV, Article 1"),
        (ISC, "Article 2 d) Chapter IV Appendix L", "Appendix L, Chapter IV, Article 2 d)"),
        (ISC, "Appendix H 2.5.4.1.b", "Appendix H, Article 2.5.4.1 b)"),
        (ISC, "Appendix H, Article 2.5.5.b)", "Appendix H, Article 2.5.5 b)"),
        (GUIDELINES, "  Section 4.2   of the Guidelines ", "Section 4.2 of the Guidelines"),
    ],
)
def test_one_spelling_per_code(code, ref, expected):
    assert canonical(code, ref) == expected
    assert canonical(code, expected) == expected  # idempotent


def test_unreadable_references_and_unknown_codes_raise():
    with pytest.raises(ValueError):
        canonical(F1_SPORTING_REGULATIONS, "the pit lane rules")
    with pytest.raises(ValueError):
        canonical("F1_TECHNICAL_REGULATIONS", "3.5.9")


@pytest.mark.parametrize(
    ("code", "line", "expected"),
    [
        (F1_REGULATIONS, "ARTICLE B4: SESSIONS (LTCS)", ("B4", "SESSIONS (LTCS)")),
        (F1_REGULATIONS, "B1.6.2 Pit Lane Safety", ("B1.6.2", "Pit Lane Safety")),
        (F1_REGULATIONS, "B1.6.2a applies", None),
        (F1_REGULATIONS, "34.14 In all cases", None),
        (F1_SPORTING_REGULATIONS, "34) PIT ENTRY", ("34", "PIT ENTRY")),
        (F1_SPORTING_REGULATIONS, "34.14 In all cases", ("34.14", "In all cases")),
        (F1_SPORTING_REGULATIONS, "34.14a) applies", None),
        (F1_SPORTING_REGULATIONS, "24 hours before", None),
    ],
)
def test_f1_heading(code, line, expected):
    assert f1_heading(code, line) == expected


@pytest.mark.parametrize(
    ("code", "levels"),
    [
        (F1_REGULATIONS, ["B1.9.6b.iii", "B1.9.6b", "B1.9.6", "B1.9", "B1", None]),
        (F1_SPORTING_REGULATIONS, ["34.14a", "34.14", "34", None]),
        (ISC, ["Article 12.2.1 c) i)", "Article 12.2.1 c)", "Article 12.2.1", "Article 12.2"]),
        (ISC, ["Article 12.2", "Article 12", None]),
        (ISC, ["Appendix L, Chapter IV, Article 2 d)", "Appendix L, Chapter IV, Article 2", None]),
        (GUIDELINES, ["Penalties, Speeding by 5.5", None]),
    ],
)
def test_parent_goes_one_level_up(code, levels):
    for level, above in zip(levels, levels[1:], strict=False):
        assert parent(code, level) == above
