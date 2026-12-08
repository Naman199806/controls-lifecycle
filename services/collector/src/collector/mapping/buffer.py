"""Store-and-forward buffer for a live connection's raw values (SQLite on the collector's disk).

Values go here first, so an internet or API outage loses nothing: the uplink sends the oldest first and deletes a
batch only once the API accepted it. Past `max_rows` the oldest values are dropped (and counted) so a long outage
cannot fill the disk. This file is the collector's own local state, never a plant system.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable

from collector.sources.base import Value

SCHEMA = """
CREATE TABLE IF NOT EXISTS signal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    address TEXT NOT NULL, ts TEXT NOT NULL, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stats (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
"""


def _plain(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    return str(v)


class SignalBuffer:
    def __init__(self, path: Path | str, *, max_rows: int = 2_000_000) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.max_rows = max_rows
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._db.commit()

    @property
    def dropped(self) -> int:
        with self._lock:
            r = self._db.execute("SELECT value FROM stats WHERE name = 'dropped'").fetchone()
        return int(r[0]) if r else 0

    def add(self, values: Iterable[Value]) -> int:
        rows = [(v.address, v.ts.isoformat(), json.dumps(_plain(v.value))) for v in values]
        if not rows:
            return 0
        with self._lock:
            self._db.executemany("INSERT INTO signal (address, ts, value) VALUES (?, ?, ?)", rows)
            n = self._db.execute("SELECT COUNT(*) FROM signal").fetchone()[0]
            over = n - self.max_rows
            if over > 0:
                self._db.execute("DELETE FROM signal WHERE id IN (SELECT id FROM signal ORDER BY id LIMIT ?)", (over,))
                self._db.execute("INSERT INTO stats(name, value) VALUES ('dropped', ?) "
                                 "ON CONFLICT(name) DO UPDATE SET value = value + excluded.value", (over,))
            self._db.commit()
        return len(rows)

    def batch(self, limit: int) -> tuple[list[int], list[dict[str, Any]]]:
        with self._lock:
            got = self._db.execute("SELECT id, address, ts, value FROM signal ORDER BY id LIMIT ?", (limit,)).fetchall()
        return [r[0] for r in got], [{"address": r[1], "ts": r[2], "value": json.loads(r[3])} for r in got]

    def delete(self, ids: list[int]) -> None:
        if not ids:
            return
        with self._lock:
            self._db.executemany("DELETE FROM signal WHERE id = ?", [(i,) for i in ids])
            self._db.commit()

    def count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM signal").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._db.close()


__all__ = ["SignalBuffer"]
