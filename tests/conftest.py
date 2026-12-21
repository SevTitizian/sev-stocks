"""Shared setup for the tests.

Imports the app's modules from the project folder, and keeps every file the
tests write (the news cache, the track record, settings) in a temporary
folder, never the project's own.
"""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
# Set before news_impact is imported: it reads these once
os.environ["SEV_STOCKS_DATA_DIR"] = tempfile.mkdtemp(prefix="sev-stocks-tests-")
atexit.register(shutil.rmtree, os.environ["SEV_STOCKS_DATA_DIR"], ignore_errors=True)
os.environ.pop("SEV_STOCKS_MODEL", None)
sys.path.insert(0, str(PROJECT))

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

import news_impact as news  # noqa: E402
import track_record  # noqa: E402


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    """A fresh, empty data folder for each test."""
    monkeypatch.setattr(news, "DATA_DIR", tmp_path)
    monkeypatch.setattr(news, "CACHE", tmp_path / "news_cache.json")
    monkeypatch.setattr(news, "_cache", None)
    monkeypatch.setattr(track_record, "LOG", tmp_path / "news_log.json")
    return tmp_path


def ny(text: str) -> pd.Timestamp:
    """A time in New York."""
    return pd.Timestamp(text, tz="America/New_York")


def article(title: str, when: pd.Timestamp | None = None, n: int = 0) -> news.Article:
    when = when if when is not None else pd.Timestamp("2026-12-18 15:00", tz="UTC")
    return news.Article(f"a{n}", title, "Test", f"https://example.com/{n}", when.tz_convert("UTC"), ())
