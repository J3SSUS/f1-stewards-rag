"""The fia.com page readers, on small hand-made pages with the structure seen on the site (E1.2).
Titles and file names are invented."""

from datetime import datetime
from zoneinfo import ZoneInfo

from src.ingestion import fia_site

CHAMP = fia_site.CHAMPIONSHIP_PATH
EVENTS = f"{CHAMP}/season/season-2026-2072/event"
PARIS = ZoneInfo("Europe/Paris")

SEASON_PAGE = f"""
<select id="facetapi_select_facet_form_3">
  <option value="{CHAMP}">SEASON 2026</option>
  <option value="{CHAMP}/season/season-2025-2071">SEASON 2025</option>
  <option value="{CHAMP}/season/season-2022-2005">SEASON 2022</option>
</select>
<select id="facetapi_select_facet_form_1">
  <option value="/documents/season/season-2026-2072">FIA Formula One World Championship</option>
</select>
<select id="facetapi_select_facet_form_2">
  <option value="0">Event</option>
  <option value="{EVENTS}/Monaco%20Grand%20Prix">Monaco Grand Prix</option>
  <option value="{EVENTS}/S%C3%A3o%20Paulo%20Grand%20Prix">São Paulo Grand Prix</option>
</select>
"""


def row(key, inner):
    return f"""<li class="document-row key-{key}">
<div class="panelizer-view-mode node node-teaser node-decision-document node-1">{inner}</div>
</li>"""


def published(when):
    return f"""<div class="published"><div class="field field-name-field-published-date">
<div class="field-items"><div class="field-item even">Published on
<span  class="date-display-single">{when}</span> CET</div></div></div></div>"""


def wrapped_title(title):
    return f"""<div class="title"><div class="field field-name-title-field field-type-text">
<div class="field-items"><div class="field-item even">{title}</div></div></div></div>"""


EVENT_PAGE = f"""
<div class="decision-document-list"><ul class="event-wrapper"><li>
<div class="event-title active">Monaco Grand Prix</div>
<ul class="document-type-wrapper open"><li><ul class="document-row-wrapper non-categorised">
{
    row(
        99,
        '<a href="/system/files/decision-document/2026_monaco_-_decision_-_car_10.pdf" download>'
        + wrapped_title("DOC 99 - Decision - Car 10 (Document 73)")
        + published("12.06.26 14:15")
        + "</a>",
    )
}
{
    row(
        98,
        '<div class="recalled-document">'
        + wrapped_title("Recalled - DOC 98 - Summons - Car 4")
        + published("11.06.26 09:00")
        + "</div>",
    )
}
{
    row(
        97,
        '<a href="/system/files/documents/doc_97_-_revised_classification.pdf" download>'
        + '<div class="title">\n  Doc 97 - Revised Classification &amp; Points\n  </div>'
        + published("05.09.26 19:15")
        + "</a>",
    )
}
{
    row(
        1,
        '<a href="/sites/default/files/decision-document/2022 Monaco - Car 1.pdf" download>'
        + wrapped_title("Offence - Car 1 - Speeding")
        + published("29.05.22 19:39")
        + "</a>",
    )
}
</ul></li></ul></li></ul></div>
"""


def test_seasons_come_from_the_selector_including_the_current_one():
    assert fia_site.seasons(SEASON_PAGE) == {
        2026: CHAMP,
        2025: f"{CHAMP}/season/season-2025-2071",
        2022: f"{CHAMP}/season/season-2022-2005",
    }


def test_events_come_from_the_event_selector():
    assert fia_site.events(SEASON_PAGE) == [
        ("Monaco Grand Prix", f"{CHAMP}/season/season-2026-2072/event/Monaco%20Grand%20Prix"),
        (
            "São Paulo Grand Prix",
            f"{CHAMP}/season/season-2026-2072/event/S%C3%A3o%20Paulo%20Grand%20Prix",
        ),
    ]


def test_every_listed_document_is_read_in_page_order():
    docs = fia_site.documents(EVENT_PAGE)
    assert [d.title for d in docs] == [
        "DOC 99 - Decision - Car 10 (Document 73)",
        "Recalled - DOC 98 - Summons - Car 4",
        "Doc 97 - Revised Classification & Points",
        "Offence - Car 1 - Speeding",
    ]


def test_the_three_path_patterns():
    urls = [d.url for d in fia_site.documents(EVENT_PAGE) if d.url]
    assert urls == [
        "https://www.fia.com/system/files/decision-document/2026_monaco_-_decision_-_car_10.pdf",
        "https://www.fia.com/system/files/documents/doc_97_-_revised_classification.pdf",
        "https://www.fia.com/sites/default/files/decision-document/2022%20Monaco%20-%20Car%201.pdf",
    ]


def test_a_recalled_entry_has_no_link():
    recalled = fia_site.documents(EVENT_PAGE)[1]
    assert recalled.recalled and recalled.url is None and recalled.doc_number == 98


def test_numbers_come_from_the_start_of_the_title_only():
    assert [d.doc_number for d in fia_site.documents(EVENT_PAGE)] == [99, 98, 97, None]
    assert fia_site.doc_number_from_title("DOC 66 -Summons - FIA (Document 62)") == 66
    assert fia_site.doc_number_from_title("Recalled DOC 21 - 2026 Monaco - Summons") == 21


def test_publication_time_is_paris_time():
    summer, winter = fia_site.documents(EVENT_PAGE)[0], fia_site.published_at("08.11.26 22:33")
    assert summer.published_at == datetime(2026, 6, 12, 14, 15, tzinfo=PARIS)
    assert summer.published_at.utcoffset().total_seconds() == 2 * 3600
    assert winter.utcoffset().total_seconds() == 3600
