"""The automatic checks of an issue."""

from src.common import refs
from src.ingestion.parsers.issue import check
from src.ingestion.parsers.regulation import Article, Parsed


def test_the_checks_of_an_issue():
    parsed = Parsed(
        [
            Article("B1", None, "GENERAL", "GENERAL", 1),
            Article(
                "B1.1",
                "B1",
                None,
                "Text\n©2026 Fédération Internationale 12\n7\n"
                "As the ©2026 Fédération Internationale says in its rules",
                1,
            ),
            Article("B2.1 a)", "B2", None, "Text", 2),
        ],
        ["B1.2 is missing"],
    )
    headers = ["#federationinternationale#", "#"]
    assert check(refs.F1_REGULATIONS, parsed, headers) == [
        "B1.2 is missing",
        "B1.1: a page header is left: ©2026 Fédération Internationale 12",
        "B2.1 a): its parent B2 does not exist",
        "B2.1 a): not a canonical reference",
    ]
