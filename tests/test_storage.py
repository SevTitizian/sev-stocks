"""stocks/storage.py: where the app keeps what it saves, and its settings."""

import json
import os
import subprocess
import sys
import threading

import pytest

from helpers import PROJECT
from stocks import storage


def data_dir_in_a_new_run(**env) -> str:
    """storage.DATA_DIR as a fresh Python sees it, with these environment
    variables (and without SEV_STOCKS_DATA_DIR unless it's one of them)."""
    clean = {k: v for k, v in os.environ.items() if k != "SEV_STOCKS_DATA_DIR"} | env
    out = subprocess.run([sys.executable, "-c", "from stocks import storage; print(storage.DATA_DIR)"],
                         cwd=PROJECT, env=clean, capture_output=True, text=True, check=True)
    return out.stdout.strip()


def test_the_data_folder_is_data_next_to_the_app():
    assert data_dir_in_a_new_run() == str(PROJECT / "data")


def test_the_data_folder_can_be_moved(tmp_path):
    assert data_dir_in_a_new_run(SEV_STOCKS_DATA_DIR=str(tmp_path)) == str(tmp_path)


def test_paths_follow_the_data_folder(data_dir):
    assert storage.path("settings.json") == data_dir / "settings.json"


def test_write_text_replaces_the_whole_file(data_dir):
    target = data_dir / "new folder" / "notes.json"
    storage.write_text(target, "first")
    storage.write_text(target, "second")
    assert target.read_text() == "second"
    assert [p.name for p in target.parent.iterdir()] == ["notes.json"]     # no temporary file left


def test_a_failed_write_leaves_the_folder_as_it_was(data_dir):
    (data_dir / "taken").mkdir()                                          # a folder where the file should go
    with pytest.raises(OSError):
        storage.write_text(data_dir / "taken", "text")
    assert [p.name for p in data_dir.iterdir()] == ["taken"]


def test_writes_at_the_same_time_dont_mix(data_dir):
    """Two browser tabs can save the same file at the same moment."""
    target = data_dir / "news_log.json"
    texts = [str(n) * 100_000 for n in range(8)]
    errors = []

    def save(text):
        try:
            for _ in range(10):
                storage.write_text(target, text)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=save, args=(text,)) for text in texts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == [] and target.read_text() in texts
    assert [p.name for p in data_dir.iterdir()] == ["news_log.json"]


def test_settings_start_empty():
    assert storage.load_settings() == {}


def test_saving_a_setting_keeps_the_others(data_dir):
    storage.save_settings(watchlist=["SHOP"])
    storage.save_settings(model="claude-haiku-5-5")
    storage.save_settings(watchlist=["SHOP", "SPY"])
    assert storage.load_settings() == {"watchlist": ["SHOP", "SPY"], "model": "claude-haiku-5-5"}
    assert json.loads((data_dir / "settings.json").read_text()) == storage.load_settings()


@pytest.mark.parametrize("text", ["{not json", "[1, 2]", ""], ids=["damaged", "not a dict", "empty"])
def test_unreadable_settings_start_over(data_dir, text):
    (data_dir / "settings.json").write_text(text)
    assert storage.load_settings() == {}
    storage.save_settings(watchlist=["SPY"])
    assert storage.load_settings() == {"watchlist": ["SPY"]}
