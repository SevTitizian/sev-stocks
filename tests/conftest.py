"""Setup every test shares.

Each test gets a fresh, empty data folder, so nothing it saves (settings, the
track record, the news cache) touches the app's own data/ folder, and nothing
one test saves leaks into the next. The `market` fixture swaps Wikipedia,
Yahoo Finance and Claude for the made-up market in fake_market.py, so the
tests run offline. Only the tests marked live use the internet, and they run
only when asked for:  pytest -m live

The track record tests run twice, once on the JSON file and once on Postgres,
when TEST_DATABASE_URL names a database they may empty (CI starts one). Without
it the Postgres half is skipped.

A run that takes longer than three minutes fails, even if every test passed.
"""

import atexit
import os
import shutil
import tempfile
import time

STARTED = time.monotonic()
BUDGET_SECONDS = 3 * 60

# Set before the app's modules are imported, since they read these once
os.environ["SEV_STOCKS_DATA_DIR"] = tempfile.mkdtemp(prefix="sev-stocks-tests-")
atexit.register(shutil.rmtree, os.environ["SEV_STOCKS_DATA_DIR"], ignore_errors=True)
os.environ.pop("SEV_STOCKS_MODEL", None)

import pytest  # noqa: E402
import streamlit as st  # noqa: E402

import fake_market  # noqa: E402
from stocks import claude_reader, earnings, market_data, snapshot, storage, track_record  # noqa: E402

TEST_DATABASE = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    """A fresh, empty data folder for each test, and nothing remembered from
    the last one: no cached quotes, prices, Claude answers or report dates."""
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(claude_reader, "_cache", None)
    monkeypatch.setattr(earnings, "_cache", None)
    monkeypatch.setattr(market_data, "_refreshed_at", 0.0)
    monkeypatch.setattr(market_data, "_yahoo_down_until", 0.0)
    snapshot.forget()
    monkeypatch.setattr(storage, "settings_store", None)
    monkeypatch.delenv("SEV_STOCKS_DEMO", raising=False)
    monkeypatch.delenv(track_record.DATABASE_ENV, raising=False)   # never a real database
    st.cache_data.clear()
    st.cache_resource.clear()
    yield tmp_path
    st.cache_data.clear()
    st.cache_resource.clear()


@pytest.fixture
def market(monkeypatch):
    """The made-up market in place of Wikipedia, Yahoo Finance and Claude."""
    fake_market.install(monkeypatch)


@pytest.fixture(params=["file", "postgres"])
def backend(request, data_dir, monkeypatch):
    """Where the track record is kept: the JSON file, or an emptied table in
    the test database (with no snapshot saved yet)."""
    if request.param == "postgres":
        if not TEST_DATABASE:
            pytest.skip("set TEST_DATABASE_URL to test the track record on Postgres")
        monkeypatch.setenv(track_record.DATABASE_ENV, TEST_DATABASE)
        track_record._backend()._run(lambda conn: conn.execute("TRUNCATE track_record"))
        with snapshot._connect() as conn:
            conn.execute("TRUNCATE snapshot")
    return request.param


# ---------- the three-minute budget ----------

_took: list[float] = []


def pytest_sessionfinish(session):
    _took.append(time.monotonic() - STARTED)
    if _took[0] > BUDGET_SECONDS and session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter):
    took = _took[0] if _took else time.monotonic() - STARTED
    if took > BUDGET_SECONDS:
        terminalreporter.write_line(f"The tests took {took:.0f} seconds, over the "
                                    f"{BUDGET_SECONDS // 60}-minute budget.", red=True, bold=True)
    else:
        terminalreporter.write_line(f"Took {took:.1f} seconds of the {BUDGET_SECONDS // 60}-minute budget.")
