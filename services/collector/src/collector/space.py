"""The disk the live buffers may use, and how long it lasts (brief 362).

One limit for all buffers of a state folder, and a floor of free disk they never take. Read by the buffer itself, the
heartbeat and `collector doctor`; the last two open the files read-only.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Iterable, Optional

MAX_BYTES = 2 * 1024**3              # the limit the installer names (collector.toml: buffer_max_mb)
FLOOR_BYTES = 1024**3                # free disk the buffers never use (buffer_free_floor_mb)
MIN_BYTES = 16 * 1024**2             # kept even on a disk already below the floor, so the last minutes are not lost
PATTERNS = ("connection-*.sqlite", "historian-*.sqlite")
RATE_STALE_S = 24 * 3600


def buffer_files(state_dir: Path | str) -> list[Path]:
    return sorted({p for pattern in PATTERNS for p in Path(state_dir).glob(pattern)})


def live_bytes(db: sqlite3.Connection) -> int:
    """Pages in use. Pages freed by deletes are reused before a file grows, so they are not counted."""
    pages, free, size = (db.execute(f"PRAGMA {p}").fetchone()[0] for p in ("page_count", "freelist_count", "page_size"))
    return (pages - free) * size


def _read(path: Path, what) -> Optional[object]:
    try:
        db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return None
    try:
        return what(db)
    except (sqlite3.Error, ValueError, TypeError):
        return None
    finally:
        db.close()


def bytes_of(paths: Iterable[Path]) -> int:
    return sum(int(_read(p, live_bytes) or 0) for p in paths)


def free_disk(where: Path) -> Optional[int]:
    try:
        return shutil.disk_usage(where).free
    except OSError:
        return None


def allowance(used: int, free: Optional[int], *, max_bytes: int, floor_bytes: int, min_bytes: int = MIN_BYTES) -> int:
    """How much the buffers may hold now: the limit, or less when the disk is near its floor."""
    room = max_bytes if free is None else min(max_bytes, used + free - floor_bytes)
    return max(min_bytes, room)


def holds_hours(state_dir: Path | str, *, max_bytes: int = MAX_BYTES, floor_bytes: int = FLOOR_BYTES,
                min_bytes: int = MIN_BYTES) -> Optional[float]:
    """Hours of outage the buffers can hold at the measured rate; None until a rate has been measured."""
    files = buffer_files(state_dir)
    rates = []
    for path in files:
        got = _read(path, lambda db: db.execute("SELECT value FROM mark WHERE name = 'rate'").fetchone())
        if got:
            try:
                rates.append(json.loads(got[0]))
            except ValueError:
                pass
    if not rates:
        return None
    newest = max(r["at"] for r in rates)
    per_second = sum(r["per_s"] * r["bytes"] for r in rates if newest - r["at"] < RATE_STALE_S)
    if per_second <= 0:
        return None
    room = allowance(bytes_of(files), free_disk(Path(state_dir)), max_bytes=max_bytes, floor_bytes=floor_bytes,
                     min_bytes=min_bytes)
    return room / per_second / 3600


def holds_words(hours: Optional[float]) -> str:
    if hours is None:
        return "how long it holds is not measured yet"
    if hours >= 24 * 60:
        return "holds more than 60 days at the current rate"
    return f"holds about {hours:.0f} hours at the current rate" if hours >= 1 else \
        "holds less than an hour at the current rate"


__all__ = ["FLOOR_BYTES", "MAX_BYTES", "MIN_BYTES", "allowance", "buffer_files", "bytes_of", "free_disk",
           "holds_hours", "holds_words", "live_bytes"]
