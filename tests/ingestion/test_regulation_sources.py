"""The regulation pages, on small hand-made pages with the structure seen on the site (E4 spike).
File names are invented."""

import re
from datetime import date
from pathlib import Path

import pytest

from src.ingestion.regulation_sources import (
    Guideline,
    Issue,
    RegulationSources,
    application_date,
    date_the_code,
    issue_path,
    listed,
    load_sources,
    select,
    set_dates,
)
from src.ingestion.run import find_issues, main, print_issues

SEASONS = [2022, 2023, 2024, 2025, 2026]
F1, SPORTING = "F1_REGULATIONS", "F1_SPORTING_REGULATIONS"


def item(title, when="01.01.26", name=None):
    name = name or title.lower().replace(" ", "_")
    return f"""<li class="list-item">
  <a href="https://www.fia.com/system/files/documents/{name}.pdf" download target="_blank">
    <div class="file-type"><div class="pdf"></div></div>
    <div class="title">{title}</div>
    <div class="published">Published on <span class="date-display-single">{when}</span></div>
  </a>
</li>"""


def page(*items):
    return f'<div class="view-grouping-content"><ul>{"".join(items)}</ul></div>'


def chosen(*items, seasons=SEASONS, guidelines=()):
    return select(listed(page(*items)), list(guidelines), seasons)


def reasons(selection):
    return {left.title: left.reason for left in selection.left_out}


def section(letter, number, day, season=2026):
    return item(f"FIA {season} F1 Regulations - Section {letter} [Sporting] - Iss {number} - {day}")


def sporting(season, issue, day):
    return item(f"FIA {season} Formula 1 Sporting Regulations - Issue {issue} - {day}")


def test_a_listed_pdf_is_read_once():
    """The "latest documents" view repeats a document, with its category in the title."""
    title = "Appendix L - Drivers&#039; conduct – 2024"
    found = listed(
        page(item(title, "11.12.24", "l"), item(f"<b>Appendix L</b> {title}", "11.12.24", "l"))
    )
    assert [(f.title, f.published_on) for f in found] == [
        ("Appendix L - Drivers' conduct – 2024", date(2024, 12, 11))
    ]
    assert found[0].url == "https://www.fia.com/system/files/documents/l.pdf"


def test_an_issue_replaced_before_its_season_is_left_out():
    result = chosen(
        section("B", "05", "2026-02-27"),
        section("B", "04", "2025-12-10"),
        section("B", "03", "2025-07-31"),
    )
    assert [(i.issue_no, i.effective_from, i.effective_to) for i in result.issues] == [
        ("04", date(2026, 1, 1), date(2026, 2, 26)),
        ("05", date(2026, 2, 27), None),
    ]
    assert list(reasons(result).values()) == ["replaced before its season"]


def test_an_issue_replaced_on_the_first_day_of_its_season_is_left_out():
    result = chosen(sporting(2025, 1, "2024-07-31"), sporting(2025, 2, "2025-01-01"))
    assert [(i.issue_no, i.effective_from) for i in result.issues] == [("2", date(2025, 1, 1))]


def test_the_sporting_regulations_end_with_their_season():
    result = chosen(sporting(2023, 8, "2023-12-06"), sporting(2024, 3, "2023-12-06"))
    assert [(i.season, i.effective_from, i.effective_to) for i in result.issues] == [
        (2023, date(2023, 12, 6), date(2023, 12, 31)),
        (2024, date(2024, 1, 1), date(2024, 12, 31)),
    ]


def test_sections_a_and_b_have_their_own_dates():
    result = chosen(section("A", "01", "2025-12-10"), section("B", "09", "2026-10-01"))
    assert [(i.code, i.section, i.effective_to) for i in result.issues] == [
        (F1, "A", None),
        (F1, "B", None),
    ]


def test_other_seasons_sections_and_the_power_unit_are_left_out():
    result = chosen(
        section("B", "01", "2026-10-19", season=2027),
        section("C", "05", "2026-02-27"),
        item("FIA 2026 Formula 1 Sporting Regulations PU – Issue 7 – 2024- 10 -17"),
        item("Formula 1 - Technical Regulations - 2022 - iss 6 - 2021-09-13"),
        item("Formula 1 - Sporting Regulations - 2021 - iss 13 - 2021-12-08"),
        item("2026 Esports International Sporting Code (FR-ENG)"),
        item("Appendix L – Reference for Super Licence Points – 2024"),
    )
    assert result.issues == []
    assert list(reasons(result).values()).count("document out of scope") == 4
    assert list(reasons(result).values()).count("season out of scope") == 2
    assert list(reasons(result).values()).count("power unit sporting regulations") == 1


def test_version_2_wins_over_version_1():
    result = chosen(sporting(2024, "6 V2", "2024-04-30"), sporting(2024, "6 v1", "2024-04-30"))
    assert [i.issue_no for i in result.issues] == ["6 V2"]
    assert list(reasons(result).values()) == ["replaced by a later version of it"]


@pytest.mark.parametrize(
    "marked", ["(FR-EN) Marked up", "(FR-EN) Marked-up", "(FR-ENG) Marked Up", "(track changes)"]
)
def test_the_clean_edition_wins_over_the_marked_up_one(marked):
    result = chosen(
        item(f"2025 International Sporting Code {marked}"),
        item("2025 International Sporting Code (FR-EN)", "22.01.25"),
    )
    [code] = result.issues
    assert (code.code, code.section, code.season) == ("ISC", None, 2025)
    assert (code.issue_no, code.effective_from) == (None, None)  # only its PDF gives them
    assert list(reasons(result).values()) == ["marked-up edition"]


def test_older_titles_take_number_and_date_from_where_they_are():
    result = chosen(
        item("Formula 1 - Sporting Regulations - 2022 - iss 9 - 2022-10-19"),
        item(
            "Formula 1 - Sporting Regulations - 2022 - published on 27.05.2020",
            name="2022_formula_1_sporting_regulations_-_iss_8_-_2022-07-19_0",
        ),
    )
    assert [(i.code, i.issue_no, i.issued_on) for i in result.issues] == [
        (SPORTING, "8", date(2022, 7, 19)),
        (SPORTING, "9", date(2022, 10, 19)),
    ]


def test_a_title_without_a_date_is_reported():
    result = chosen(item("FIA 2024 Formula 1 Sporting Regulations - Issue 3"))
    assert result.issues == []
    assert list(reasons(result).values()) == ["no issue number or date in the title"]


def test_an_appendix_edition_covers_its_whole_year():
    result = chosen(
        item("Appendix L - Conduct – 2023", "19.10.23", "l_2023_publie_le_06_decembre_2023"),
        item("Appendix H - Supervision - 2026", "19.10.26", "h_2026_published_19102026"),
        item("Appendix L - Conduct – 2027", "10.12.26", "l_2027_publie_le_10_decembre_2026_1"),
        item("Appendix L - Conduct – 2024", "11.12.24", "l_2024"),
    )
    assert [(i.section, i.issue_no, i.effective_from, i.effective_to) for i in result.issues] == [
        ("Appendix H", "2026-10-19", date(2026, 1, 1), date(2026, 12, 31)),
        ("Appendix L", "2023-12-06", date(2023, 1, 1), date(2023, 12, 31)),
    ]
    assert set(reasons(result).values()) == {
        "season out of scope",
        "no edition date in the file name",
    }


def test_appendix_l_of_the_year_before_is_only_compared():
    result = chosen(
        item("Appendix L - Conduct – 2021", "15.12.21", "l_2021_publie_le_15_december_2021"),
        item("Appendix L - Conduct – 2020", "16.12.20", "l_2020_publie_le_16_decembre_2020"),
    )
    [old] = result.issues
    assert old.compare_only and old.season == 2021 and old.effective_from is None


def test_the_code_gets_its_dates_once_its_pdf_is_read():
    def edition(season, start):
        return Issue("ISC", None, season, "Code", f"https://x/{start}", effective_from=start)

    dated = set_dates([edition(2026, date(2026, 6, 26)), edition(2026, date(2026, 1, 1))])
    assert [(i.effective_from, i.effective_to) for i in dated] == [
        (date(2026, 1, 1), date(2026, 6, 25)),
        (date(2026, 6, 26), None),
    ]


def test_guidelines_come_from_the_configuration():
    def guideline(season, number, day):
        url = f"https://www.fia.com/{number}.pdf"
        return Guideline(
            section="Penalties", season=season, issue_no=number, effective_from=day, url=url,
            source="page 1",
        )  # fmt: skip

    result = chosen(
        guidelines=[guideline(2026, "01", "2026-03-06"), guideline(2025, "1", "2025-05-14")]
    )
    assert [(i.code, i.section, i.issue_no, i.effective_to) for i in result.issues] == [
        ("GUIDELINES", "Penalties", "1", date(2026, 3, 5)),
        ("GUIDELINES", "Penalties", "01", None),
    ]


def test_the_repository_configuration_is_valid():
    sources = load_sources()
    assert set(sources.pages) == {"f1", "isc"}
    assert {(g.section, g.season) for g in sources.guidelines} == {
        (name, season) for name in ("Driving Standards", "Penalties") for season in (2025, 2026)
    }
    assert all(g.source and g.url.startswith("https://www.fia.com/") for g in sources.guidelines)


def test_the_cache_path_of_an_issue():
    def path(code, section):
        url = "https://www.fia.com/files/iss%2009.pdf"
        return issue_path(Path("cache"), Issue(code, section, 2026, "t", url))

    assert path(F1, "B") == Path("cache/2026/f1-regulations-b/iss 09.pdf")
    assert path("ISC", "Appendix L") == Path("cache/2026/isc-appendix-l/iss 09.pdf")
    assert path("ISC", None) == Path("cache/2026/isc/iss 09.pdf")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Application au 26 juin 2026 Application from 26th June 2026", date(2026, 6, 26)),
        ("Application from 1st January 2022 1 /82", date(2022, 1, 1)),
        ("Application au 1er janvier 2022", None),
    ],
)
def test_the_application_date_of_the_code(text, expected):
    assert application_date(text) == expected


CODES = [
    item("2026 International Sporting Code (FR-ENG)", "09.07.26"),
    item("2026 International Sporting Code (FR-EN)", "18.12.25"),
]


def test_the_code_is_dated_from_its_pdfs():
    pages = {
        date(2025, 12, 18): "Application from 1st January 2026",
        date(2026, 7, 9): "Application from 26th June 2026",
    }
    dated, complete = date_the_code(chosen(*CODES).issues, lambda i: pages[i.published_on])
    assert complete
    assert [(i.issue_no, i.effective_from, i.effective_to) for i in dated] == [
        ("2026-01-01", date(2026, 1, 1), date(2026, 6, 25)),
        ("2026-06-26", date(2026, 6, 26), None),
    ]
    assert [i.days_apart for i in dated] == [14, 13]


def test_an_edition_whose_pdf_is_not_cached_stays_without_date():
    dated, complete = date_the_code(chosen(*CODES).issues, lambda i: None)
    assert not complete and [i.effective_from for i in dated] == [None, None]


class FakePages:
    """A fetcher that only knows the two pages: asking for a PDF fails."""

    def __init__(self, f1, isc):
        self.pages = {"/f1": f1, "/isc": isc}

    def page(self, path):
        return self.pages[path]


def dry_run(tmp_path, capsys, code=None, season=None):
    sources = RegulationSources(cache_dir="c", pages={"f1": "/f1", "isc": "/isc"}, guidelines=[])
    appendix = item("Appendix L - Conduct – 2023", "19.10.23", "l_publie_le_06_decembre_2023")
    fetcher = FakePages(
        page(section("B", "04", "2025-12-30"), section("B", "03", "2025-07-31")),
        page(*CODES, appendix),
    )
    selection, code_dated = find_issues(fetcher, sources, SEASONS, root=tmp_path)
    print_issues(selection, code_dated, code, season)
    return capsys.readouterr().out


def test_the_dry_run_prints_dates_and_reasons_and_downloads_nothing(tmp_path, capsys):
    out = dry_run(tmp_path, capsys)
    assert re.search(r"F1_REGULATIONS B 2026 +04 +2026-01-01 +open$", out, re.M)
    assert re.search(r"ISC Appendix L 2023 .* listed 48 days apart$", out, re.M)
    assert re.search(r"ISC 2026 +\? +\? +\? +date pending: .*\(published 2025-12-18\)$", out, re.M)
    assert "4 issues to load" in out
    assert "Iss 03 - 2025-07-31: replaced before its season" in out
    assert not list(tmp_path.iterdir())


def test_the_dry_run_filters_by_code_and_season(tmp_path, capsys):
    out = dry_run(tmp_path, capsys, code="ISC", season=2023)
    assert "1 issues to load" in out and "F1_REGULATIONS" not in out and "ISC 2026" not in out


def test_regulations_checks_its_arguments_before_any_request():
    for argv in (["--season", "2019"], ["--dry-run", "--season", "2019"], ["--code", "X"]):
        with pytest.raises(SystemExit):
            main(["regulations", *argv])
