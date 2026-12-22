"""stocks/track_record.py on Postgres: what only a database can go through.
Needs TEST_DATABASE_URL, like the Postgres half of test_track_record.py."""

import contextlib
import json
import threading
import time

import psycopg
import pytest
from test_track_record import CAPS, HIST, estimate

from stocks import track_record as tr

pytestmark = pytest.mark.parametrize("backend", ["postgres"], indirect=True)


def test_two_copies_saving_at_once_keep_one_entry_per_story(backend, monkeypatch):
    # Two copies of the app (or the app and the daily job) read the same story
    # at the same moment. Each has its own connection and no lock in common
    # but the database's, as separate processes do
    url = tr._backend().url
    own = threading.local()

    def backend_of_this_copy():
        if not hasattr(own, "db"):
            own.db = tr._PostgresLog(url)
        return own.db

    monkeypatch.setattr(tr, "_backend", backend_of_this_copy)
    monkeypatch.setattr(tr, "_lock", contextlib.nullcontext())
    looking = tr._same_story

    def slow_same_story(*args):
        time.sleep(0.2)                     # long enough for the other copy to look too
        return looking(*args)

    monkeypatch.setattr(tr, "_same_story", slow_same_story)
    start = threading.Barrier(2)

    def copy():
        start.wait()
        tr.remember([estimate()])

    threads = [threading.Thread(target=copy) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(tr.entries()) == 1


def test_only_changed_entries_are_written(backend):
    tr.remember([estimate(), estimate(ticker="BBB")])
    db = tr._backend()
    before = dict(db._run(lambda c: c.execute("SELECT id, updated_at FROM track_record").fetchall()))
    tr.remember([estimate(severity=5)])                     # AAA's story got bigger
    after = dict(db._run(lambda c: c.execute("SELECT id, updated_at FROM track_record").fetchall()))
    aaa, bbb = (e["id"] for e in tr.entries())
    assert after[aaa] > before[aaa] and after[bbb] == before[bbb]


def test_a_dropped_connection_is_opened_again(backend):
    tr.remember([estimate()])
    db = tr._backend()
    with psycopg.connect(db.url, autocommit=True) as other:   # as Neon does when it scales to zero
        other.execute("SELECT pg_terminate_backend(%s)", (db.conn.info.backend_pid,))
    assert len(tr.entries()) == 1
    tr.check(HIST, CAPS)
    assert tr.entries()[0]["checked"]


def test_a_database_that_cant_be_reached(backend, monkeypatch, tmp_path):
    monkeypatch.setenv(tr.DATABASE_ENV, f"postgresql://nobody@/sev?host={tmp_path}&connect_timeout=1")
    with pytest.raises(OSError, match="Couldn't reach the track record database"):
        tr.entries()
    with pytest.raises(tr.StorageError):
        tr.remember([estimate()])
    assert tr.where() == "the database"


def test_importing_a_saved_file(backend, tmp_path):
    tr.remember([estimate()])                                # already in the database
    saved = tmp_path / "laptop" / "news_log.json"
    saved.parent.mkdir()
    old = {k: v for k, v in tr.entries()[0].items() if k != "id"}   # saved before entries had ids
    other = dict(old, ticker="CCC")
    saved.write_text(json.dumps({"version": 1, "entries": [old, other]}))
    assert tr.import_file(saved) == 1
    assert tr.import_file(saved) == 0                        # nothing twice
    log = tr.entries()
    assert [e["ticker"] for e in log] == ["AAA", "CCC"] and len({e["id"] for e in log}) == 2
