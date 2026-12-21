"""The calendar: FastF1 events in `events`, and the match from FIA event names to them.

The FastF1 `EventName` is the canonical name (DECISIONS 2026-12-17). An FIA event page is matched
to an event of the same season by a normalised name, then through `config/event_aliases.json`.
A page that still does not match is reported, never created: two sources of names would give two
rows for one event.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from pydantic import BaseModel

from src.common.config import CONFIG_DIR, load_json_config


@dataclass(frozen=True)
class Event:
    season: int
    name: str  # as stored in `events`
    round: int | None  # empty for testing events
    event_date: date | None  # race day; the last day of a test
    base_name: str = ""  # the FastF1 EventName, before any date added to `name`

    def __post_init__(self):
        if not self.base_name:
            object.__setattr__(self, "base_name", self.name)


class EventAliases(BaseModel):
    aliases: dict[str, str]  # FIA event name -> FastF1 event name
    sponsor_words: list[str]


def load_aliases(directory: Path = CONFIG_DIR) -> EventAliases:
    return load_json_config("event_aliases", EventAliases, directory)


# --- FastF1 schedule -> events ------------------------------------------------------------------


def events_from_schedule(season: int, rows: Iterable[Mapping]) -> list[Event]:
    """Build the events of one season from FastF1 schedule rows.

    A row needs `RoundNumber`, `EventName`, `EventDate` and `EventFormat`. Testing events keep
    `round` empty; two of them with the same name get their date in the name.
    """
    events = []
    for row in rows:
        testing = row["EventFormat"] == "testing" or not row["RoundNumber"]
        events.append(
            Event(
                season=season,
                name=str(row["EventName"]).strip(),
                round=None if testing else int(row["RoundNumber"]),
                event_date=_as_date(row["EventDate"]),
            )
        )
    names = [e.name for e in events]
    return [
        Event(e.season, f"{e.name} ({e.event_date.isoformat()})", e.round, e.event_date, e.name)
        if names.count(e.name) > 1 and e.round is None and e.event_date
        else e
        for e in events
    ]


def schedule_from_fastf1(season: int, cache_dir: Path) -> list[Event]:
    """The events of `season` from FastF1 (needs the `ingest` dependency group and the network)."""
    import fastf1  # imported here: FastF1 pulls pandas and matplotlib

    cache_dir.mkdir(parents=True, exist_ok=True)
    fastf1.Cache.configure(cache_dir=str(cache_dir))
    schedule = fastf1.get_event_schedule(season, include_testing=True)
    return events_from_schedule(season, (row for _, row in schedule.iterrows()))


def _as_date(value) -> date | None:
    if value is None or value != value:  # NaT and NaN are not equal to themselves
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def in_window(events: Iterable[Event], start: date, end: date) -> list[Event]:
    """Events whose date falls in `[start, end]`: what `--from` and `--to` select."""
    return [e for e in events if e.event_date and start <= e.event_date <= end]


# --- FIA event name -> event --------------------------------------------------------------------


def normalise_event_name(name: str, sponsor_words: Iterable[str] = ()) -> str:
    """`2023 SÃO PAULO GRAND PRIX` -> `sao paulo`: no accents, case, sponsors, F1 or Grand Prix."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"^\s*\d{4}\s+", "", text)  # a season in front
    text = re.sub(r"\(\d{4}-\d{2}-\d{2}\)", " ", text)  # the date given to a repeated test
    for word in sorted(sponsor_words, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(word.lower())}(?!\w)", " ", text)
    text = re.sub(r"\b(formula (1|one)|f1|grand prix)\b", " ", text)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


class EventMatcher:
    """Finds the event of an FIA event page and remembers the pages it could not match."""

    def __init__(self, events: Iterable[Event], aliases: EventAliases):
        self.sponsors = aliases.sponsor_words
        self.aliases = {self._key(fia): fastf1 for fia, fastf1 in aliases.aliases.items()}
        self.by_key: dict[tuple[int, str], list[Event]] = {}
        for event in events:
            self.by_key.setdefault((event.season, self._key(event.base_name)), []).append(event)
        self.unmatched: list[tuple[int, str]] = []

    def _key(self, name: str) -> str:
        return normalise_event_name(name, self.sponsors)

    def ambiguous(self, season: int, fia_name: str) -> bool:
        """The name fits several events (repeated tests): `match` needs `near`."""
        key = self._key(fia_name)
        found = self.by_key.get((season, key)) or self.by_key.get(
            (season, self._key(self.aliases.get(key, ""))), []
        )
        return len(found) > 1

    def match(self, season: int, fia_name: str, near: date | None = None) -> Event | None:
        """The event of `fia_name` in `season`, or None (and the page is reported).

        When the name fits several events (repeated tests), the one with the date nearest to
        `near` is chosen; without `near` the page is reported instead of guessed.
        """
        key = self._key(fia_name)
        candidates = self.by_key.get((season, key))
        if not candidates and key in self.aliases:
            candidates = self.by_key.get((season, self._key(self.aliases[key])))
        if candidates and len(candidates) > 1:
            dated = [e for e in candidates if e.event_date]
            if near and dated:
                return min(dated, key=lambda e: abs((e.event_date - near).days))
            candidates = None
        if not candidates:
            if (season, fia_name) not in self.unmatched:
                self.unmatched.append((season, fia_name))
            return None
        return candidates[0]


# --- database -----------------------------------------------------------------------------------

UPSERT = """
    insert into events (season, name, round, event_date) values (%s, %s, %s, %s)
    on conflict (season, name) do update
        set round = excluded.round, event_date = excluded.event_date
    where (events.round, events.event_date) is distinct from (excluded.round, excluded.event_date)
    returning event_id
"""


def store_events(conn, events: Iterable[Event]) -> int:
    """Insert new events and update a changed round or date. Returns the rows written."""
    written = 0
    with conn.cursor() as cur:
        for e in events:
            cur.execute(UPSERT, (e.season, e.name, e.round, e.event_date))
            written += cur.fetchone() is not None
    return written


def load_events(conn) -> list[Event]:
    rows = conn.execute("select season, name, round, event_date from events").fetchall()
    return [Event(season, name, round_, day, _base(name)) for season, name, round_, day in rows]


def _base(name: str) -> str:
    return re.sub(r"\s*\(\d{4}-\d{2}-\d{2}\)$", "", name)
