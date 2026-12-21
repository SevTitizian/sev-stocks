"""Where the app keeps what it saves between runs, and its settings.

Everything goes in one folder: data/ next to the app, or the folder
SEV_STOCKS_DATA_DIR names. Files are written to a temporary file first and
then swapped in, so a crash never leaves half a file behind.
"""

from __future__ import annotations

import json
import os
import threading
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
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text)
        tmp.replace(target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def load_settings() -> dict:
    """What the app remembers between runs: the watchlist, the Claude model,
    and whether to scale estimates by the track record."""
    try:
        settings = json.loads(path(SETTINGS).read_text())
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}


def save_settings(**changes) -> None:
    write_text(path(SETTINGS), json.dumps(load_settings() | changes, indent=2))
