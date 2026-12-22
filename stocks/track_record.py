"""A record of the app's news estimates, checked against what happened.

Whenever the app reads the news it saves each event's estimate: the stock, the
kind of news, its severity and the move it expects from the close before the
news. Three trading days later it measures the move that actually happened,
on the same terms as "moved since the news" (minus the rest of the top 50's
move, except for market-wide news). The scorecard says how often the
estimates got the direction right and how big the moves really were, which
gives a factor to scale future estimates by.

Stories whose headlines already report the move ("X jumps 5% after...") are
saved but not counted: the headline gives the answer away.

The record is kept in news_log.json in the data folder, or, when
SEV_STOCKS_DATABASE_URL names a Postgres database, in its track_record table.
The database is for a deployed copy, whose files don't survive a restart, and
for the daily job (stocks/daily.py) that keeps the record growing while nobody
has the app open. Each change runs in one transaction under a lock, so the app
and the job never overwrite each other's entries.

Nothing here uses Streamlit.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from stocks import estimates, keyword_reader, market_hours, storage
from stocks.news import NEW_YORK, Reading

LOG = "news_log.json"
DATABASE_ENV = "SEV_STOCKS_DATABASE_URL"   # its own name, so it can't pick up another app's DATABASE_URL
HORIZON = 3            # trading days after the news to measure the move over
SAME_STORY_DAYS = 5    # the same kind of news for a stock this close together is one story
MIN_TO_SCALE = 20      # checked estimates needed before the app offers to rescale
# How many checked estimates of one kind of news it takes for that kind's own
# record to count as much as the overall one (see scale_factors)
KIND_WEIGHT = 10
GIVE_UP_DAYS = 30      # stop waiting for prices that never came
MAJOR = 4              # severity that pops up an alert

_lock = threading.Lock()   # every browser tab runs in the same process


class StorageError(OSError):
    """The record couldn't be read or saved: the database didn't answer, or
    refused. An OSError, like a disk that can't be written, so callers handle
    both the same way."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _new_id() -> str:
    return uuid.uuid4().hex


def log_path() -> Path:
    """The file the record is kept in when there's no database."""
    return storage.path(LOG)


class _FileLog:
    """The record as one JSON file, rewritten whole on every change."""

    def read(self) -> list[dict]:
        try:
            text = log_path().read_text()
        except OSError:
            return []
        try:
            log = list(json.loads(text)["entries"])
        except (ValueError, KeyError, TypeError):
            # Keep a damaged file rather than writing over it
            log_path().replace(storage.path(f"news_log.broken-{datetime.now():%Y%m%d-%H%M%S}.json"))
            return []
        for entry in log:
            entry.setdefault("id", _new_id())      # entries saved before they had ids
        return log

    def update(self, change: Callable[[list[dict]], list[dict]]) -> list[dict]:
        log = self.read()
        if change(log):
            self.replace(log)
        return log

    def replace(self, entries: list[dict]) -> None:
        storage.write_text(log_path(), json.dumps({"version": 1, "entries": entries}, indent=1))


class _PostgresLog:
    """The record as rows of a Postgres table, one entry (as JSON) a row. Only
    the entries a change touches are written."""

    SCHEMA = """
        CREATE TABLE IF NOT EXISTS track_record (
            id text PRIMARY KEY,
            seq bigint GENERATED ALWAYS AS IDENTITY,    -- keeps the entries in the order they came
            entry jsonb NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )"""
    LOCK = 0x5E57_0C55         # any number of our own, for pg_advisory_xact_lock
    UPSERT = """
        INSERT INTO track_record (id, entry) VALUES (%s, %s)
        ON CONFLICT (id) DO UPDATE SET entry = EXCLUDED.entry, updated_at = now()"""

    def __init__(self, url: str):
        self.url = url
        self.conn = None

    def _connection(self):
        import psycopg

        if self.conn is None or self.conn.closed or self.conn.broken:
            # prepare_threshold=None: Neon's pooled connections can't keep
            # prepared statements from one transaction to the next
            self.conn = psycopg.connect(self.url, autocommit=True, connect_timeout=10,
                                        prepare_threshold=None)
            self.conn.execute(self.SCHEMA)
        return self.conn

    def _run(self, work):
        """Do `work(connection)`, connecting again once if the connection had
        dropped (Neon closes idle ones when it scales to zero)."""
        import psycopg

        for attempt in range(2):
            try:
                return work(self._connection())
            except psycopg.OperationalError as e:
                if self.conn is not None:
                    self.conn.close()
                self.conn = None
                if attempt:
                    raise StorageError(f"Couldn't reach the track record database: {e}") from e
            except psycopg.Error as e:
                raise StorageError(f"The track record database refused a request: {e}") from e

    @staticmethod
    def _rows(conn) -> list[dict]:
        return [row[0] for row in conn.execute("SELECT entry FROM track_record ORDER BY seq")]

    def read(self) -> list[dict]:
        return self._run(self._rows)

    def update(self, change: Callable[[list[dict]], list[dict]]) -> list[dict]:
        from psycopg.types.json import Jsonb

        def work(conn):
            with conn.transaction():
                # One change at a time across every copy of the app and the daily job
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (self.LOCK,))
                log = self._rows(conn)
                changed = {e["id"]: e for e in change(log)}
                if changed:
                    with conn.cursor() as cur:
                        cur.executemany(self.UPSERT, [(i, Jsonb(e)) for i, e in changed.items()])
                return log

        return self._run(work)

    def replace(self, entries: list[dict]) -> None:
        from psycopg.types.json import Jsonb

        def work(conn):
            with conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (self.LOCK,))
                conn.execute("DELETE FROM track_record")
                with conn.cursor() as cur:
                    cur.executemany(self.UPSERT, [(e.setdefault("id", _new_id()), Jsonb(e)) for e in entries])

        self._run(work)


_FILE = _FileLog()
_databases: dict[str, _PostgresLog] = {}


def _backend() -> _FileLog | _PostgresLog:
    """The database if SEV_STOCKS_DATABASE_URL names one, else the file. Looked
    up on every call, so tests can switch."""
    url = os.environ.get(DATABASE_ENV)
    if not url:
        return _FILE
    if url not in _databases:
        _databases[url] = _PostgresLog(url)
    return _databases[url]


def where() -> str:
    """Where the record is kept, in words."""
    return "the database" if os.environ.get(DATABASE_ENV) else "news_log.json"


def _update(change: Callable[[list[dict]], list[dict]]) -> list[dict]:
    """Load the record, let `change` edit it in place and return the entries it
    added or changed, and save those. Returns the whole record. `change` may
    run twice if the database connection drops, so it starts from what it's given."""
    with _lock:
        return _backend().update(change)


def _save(entries: list[dict]) -> None:
    """Replace the whole record (the tests set one up with this)."""
    with _lock:
        _backend().replace(entries)


def entries() -> list[dict]:
    """Every saved estimate, oldest first."""
    with _lock:
        return _backend().read()


def import_file(path: Path) -> int:
    """Copy the estimates in a news_log.json into the record, skipping any it
    already has, and return how many were added. For moving a record kept on
    one computer into the database."""
    found = list(json.loads(Path(path).read_text())["entries"])

    def same(e: dict) -> tuple:
        return e["ticker"], e["kind"], e["direction"], e["start"], e["title"]

    def change(log: list[dict]) -> list[dict]:
        have = {same(e) for e in log}
        added = []
        for entry in found:
            if same(entry) not in have:
                entry = dict(entry, id=entry.get("id") or _new_id())
                log.append(entry)
                added.append(entry)
                have.add(same(entry))
        return added

    added: list[dict] = []

    def counting(log: list[dict]) -> list[dict]:
        added[:] = change(log)      # only the last attempt counts if it runs twice
        return added

    _update(counting)
    return len(added)


def waiting_for(log: list[dict], hist: pd.DataFrame) -> list[str]:
    """Stocks with estimates still to check whose prices aren't in `hist`:
    ones that have left the top 50 or the watchlist since."""
    return sorted({e["ticker"] for e in log if "checked" not in e and e["ticker"] not in hist})


def _same_story(log: list[dict], ticker: str, kind: str, direction: int,
                day: pd.Timestamp) -> dict | None:
    for entry in reversed(log):
        if (entry["ticker"] == ticker and entry["kind"] == kind and entry["direction"] == direction
                and abs((pd.Timestamp(entry["start"]) - day).days) <= SAME_STORY_DAYS):
            return entry
    return None


def remember(readings: list[tuple[str, str, Reading, estimates.Outlook]]) -> list[dict]:
    """Save the estimates in these readings, each (ticker, company, reading,
    outlook). Reading the same story again updates its entry instead of adding
    another, until it's been checked. Returns the entries that are new, or that
    just became major news, so the app can point them out."""
    noteworthy: list[dict] = []

    def change(log: list[dict]) -> list[dict]:
        noteworthy.clear()                  # in case it runs again
        changed = []
        for ticker, company, reading, outlook in readings:
            for event, eo in zip(reading.events, outlook.events):
                if eo.day is None:
                    continue
                start = eo.day.strftime("%Y-%m-%d")
                reported = any(keyword_reader.reports_own_move(a.title, ticker, company) for a in event.articles)
                entry = _same_story(log, ticker, event.kind, event.direction, eo.day)
                if entry is None:
                    entry = {
                        "ticker": ticker, "company": company, "kind": event.kind,
                        "direction": event.direction, "severity": event.severity,
                        "title": event.title, "link": event.articles[0].link, "start": start,
                        "sigma": outlook.sigma, "adjusted": eo.adjusted, "reported": reported,
                        "reader": reading.reader, "model": reading.model, "saved": _now(),
                        "id": _new_id(),
                    }
                    entry["base"] = event.direction * estimates.SEVERITY_SIGMAS[event.severity] * outlook.sigma
                    log.append(entry)
                    noteworthy.append(entry)
                    changed.append(entry)
                    continue
                if "checked" in entry:
                    continue                       # measured already: leave it as it was
                update = {
                    "severity": max(entry["severity"], event.severity),
                    "start": min(entry["start"], start),
                    "reported": entry["reported"] or reported,
                    "reader": reading.reader, "model": reading.model,
                }
                if event.severity >= entry["severity"]:
                    update["title"] = event.title
                update["base"] = (entry["direction"] * estimates.SEVERITY_SIGMAS[update["severity"]]
                                  * entry["sigma"])
                if any(entry.get(k) != v for k, v in update.items()):
                    if update["severity"] >= MAJOR > entry["severity"]:
                        noteworthy.append(entry)
                    entry.update(update)
                    changed.append(entry)
        return changed

    _update(change)
    return noteworthy


def check(hist: pd.DataFrame, caps: pd.Series, now: pd.Timestamp | None = None) -> list[dict]:
    """Measure the actual move for each entry whose three trading days have
    passed, using daily closes (`hist`) and the top 50's market caps (`caps`)
    for the market's move. Returns every entry."""
    now = now if now is not None else pd.Timestamp.now(tz=NEW_YORK)

    def change(log: list[dict]) -> list[dict]:
        changed = []
        for entry in log:
            if "checked" in entry:
                continue
            start = pd.Timestamp(entry["start"])
            closes = estimates.closes_of(hist, entry["ticker"])
            if start not in closes.index:
                if now.tz_localize(None) - start > pd.Timedelta(days=GIVE_UP_DAYS):
                    entry.update(checked=_now(), actual=None)   # its prices never showed up
                    changed.append(entry)
                continue
            i = closes.index.get_loc(start)
            if i + HORIZON >= len(closes):
                continue
            end = closes.index[i + HORIZON]
            if market_hours.close_time(end.date()) > now:
                continue                           # that day hasn't closed yet
            actual = estimates.move_between(hist, caps, entry["ticker"], start, end, entry["adjusted"])
            entry.update(end=end.strftime("%Y-%m-%d"), actual=actual, checked=_now())
            changed.append(entry)
        return changed

    return _update(change)


def counted(log: list[dict]) -> pd.DataFrame:
    """The checked estimates that count: measured, and not given away by a
    headline that reports the move. Adds "toward", the actual move in the
    direction the estimate pointed (positive means it went the expected way)."""
    rows = pd.DataFrame([e for e in log if e.get("actual") is not None and not e.get("reported")])
    if rows.empty:
        return rows
    return rows.assign(toward=rows["actual"] * rows["direction"])


def scorecard(log: list[dict]) -> dict | None:
    """How the estimates have done: how many were checked, the share that got
    the direction right, the average size of the estimate, the average move the
    expected way, and their ratio (the scale)."""
    rows = counted(log)
    if rows.empty:
        return None
    estimated = float(rows["base"].abs().mean())
    actual = float(rows["toward"].mean())
    return {"checked": len(rows), "right": float((rows["toward"] > 0).mean()),
            "estimated": estimated, "actual": actual,
            "scale": actual / estimated if estimated else None}


def by(log: list[dict], key: str) -> pd.DataFrame:
    """The scorecard for each value of `key` (such as "severity")."""
    rows = counted(log)
    if rows.empty:
        return pd.DataFrame()
    groups = rows.groupby(key)
    return pd.DataFrame({
        "Checked": groups.size(),
        "Right direction": groups["toward"].apply(lambda s: (s > 0).mean()),
        "Estimated move": groups["base"].apply(lambda s: s.abs().mean()),
        "Actual move the expected way": groups["toward"].mean(),
    })


def scale_factor(log: list[dict]) -> float | None:
    """What to multiply estimates by to match the track record. None until
    enough estimates have been checked, or if on average they haven't pointed
    the right way (no scale fixes that)."""
    card = scorecard(log)
    if not card or card["checked"] < MIN_TO_SCALE or not card["scale"] or card["scale"] <= 0:
        return None
    return _clamp(card["scale"])


def _clamp(factor: float) -> float:
    return min(3.0, max(0.25, factor))


def scale_factors(log: list[dict]) -> dict[str, float] | None:
    """A scale for each kind of news (contract, legal, ...), and "*" for kinds
    with no checked estimates yet. None when scale_factor is.

    Each kind's own ratio is blended with the overall scale, weighted by how
    many estimates of that kind were checked: with 10 checked they count
    equally, and a kind with two lucky estimates barely moves from the
    overall scale. A kind that has mostly moved the wrong way is scaled down
    as far as it goes (0.25)."""
    overall = scale_factor(log)
    if overall is None:
        return None
    factors = {"*": overall}
    for kind, group in counted(log).groupby("kind"):
        estimated = group["base"].abs().mean()
        own = _clamp(group["toward"].mean() / estimated) if estimated else overall
        n = len(group)
        factors[kind] = _clamp((n * own + KIND_WEIGHT * overall) / (n + KIND_WEIGHT))
    return factors
