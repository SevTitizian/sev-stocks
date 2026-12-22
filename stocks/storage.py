"""Where the app keeps what it saves between runs, and its settings.

Everything goes in one folder: data/ next to the app, or the folder
SEV_STOCKS_DATA_DIR names. Files are written to a temporary file first and
then swapped in, so a crash never leaves half a file behind.
"""

from __future__ import annotations

import json
import os
import pickle
import threading
from collections.abc import Callable
from pathlib import Path

DATA_DIR = Path(os.environ.get("SEV_STOCKS_DATA_DIR")
                or Path(__file__).resolve().parent.parent / "data")
SETTINGS = "settings.json"


def path(name: str) -> Path:
    """A file in the data folder. Looked up on every call, so tests can point
    DATA_DIR somewhere else."""
    return DATA_DIR / name


def write_text(target: Path, text: str) -> None:
    """Replace a file's contents in one step, creating its folder if needed.
    Each write has its own temporary file, so two browser tabs saving the
    same file at once can't mix their halves."""
    write_bytes(target, text.encode())


def write_bytes(target: Path, data: bytes) -> None:
    """write_text, for a file that isn't text."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def save_frames(name: str, frames) -> None:
    """Save pandas data (a DataFrame, or a dict of them) for the next run."""
    write_bytes(path(name), pickle.dumps(frames))


def load_frames(name: str):
    """What save_frames saved, or None if there's nothing usable. These files
    are the app's own, written by save_frames; a damaged one or one from
    another pandas version is ignored and written again."""
    try:
        return pickle.loads(path(name).read_bytes())
    except Exception:
        return None


# Where settings live instead of settings.json, when set. The public demo sets
# it to each visitor's own session, so one visitor's watchlist isn't another's.
settings_store: Callable[[], dict] | None = None


def load_settings() -> dict:
    """What the app remembers between runs: the watchlist, the Claude model,
    and whether to scale estimates by the track record."""
    if settings_store is not None:
        return dict(settings_store())
    try:
        settings = json.loads(path(SETTINGS).read_text())
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}


def save_settings(**changes) -> None:
    if settings_store is not None:
        settings_store().update(changes)
        return
    write_text(path(SETTINGS), json.dumps(load_settings() | changes, indent=2))
