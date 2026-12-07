"""SQLite outbox: dedupe by sha256 and offline queue with exponential backoff."""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    sha256 TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    size INTEGER NOT NULL,
    state TEXT NOT NULL,             -- pending | uploaded | done | failed | rejected
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at REAL NOT NULL DEFAULT 0,
    job_id TEXT,
    last_error TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS files_state ON files(state, next_attempt_at);
"""


@dataclass(frozen=True)
class Item:
    sha256: str
    path: str
    size: int
    state: str
    attempts: int
    next_attempt_at: float
    job_id: str | None
    last_error: str | None


def backoff_seconds(attempts: int, base: float = 5.0, cap: float = 900.0) -> float:
    """5s, 10s, 20s ... capped at 15 min. Deterministic (no jitter) so tests are exact."""
    return min(cap, base * (2 ** max(0, attempts - 1)))


class Outbox:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def add(self, sha256: str, path: str, size: int, now: float | None = None) -> bool:
        """Queue a file. Returns False if this content (sha256) was already seen."""
        now = time.time() if now is None else now
        cur = self.db.execute(
            "INSERT OR IGNORE INTO files(sha256, path, size, state, created_at, updated_at) "
            "VALUES (?, ?, ?, 'pending', ?, ?)", (sha256, path, size, now, now))
        self.db.commit()
        return cur.rowcount == 1

    def seen(self, sha256: str) -> bool:
        return self.db.execute("SELECT 1 FROM files WHERE sha256=?", (sha256,)).fetchone() is not None

    def get(self, sha256: str) -> Item | None:
        r = self.db.execute("SELECT * FROM files WHERE sha256=?", (sha256,)).fetchone()
        return _item(r) if r else None

    def due(self, now: float, limit: int = 20) -> list[Item]:
        rows = self.db.execute(
            "SELECT * FROM files WHERE state='pending' AND next_attempt_at<=? ORDER BY created_at LIMIT ?",
            (now, limit)).fetchall()
        return [_item(r) for r in rows]

    def in_state(self, state: str) -> list[Item]:
        return [_item(r) for r in self.db.execute("SELECT * FROM files WHERE state=?", (state,))]

    def mark(self, sha256: str, state: str, *, job_id: str | None = None, error: str | None = None,
             now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.db.execute(
            "UPDATE files SET state=?, job_id=COALESCE(?, job_id), last_error=?, updated_at=? WHERE sha256=?",
            (state, job_id, error, now, sha256))
        self.db.commit()

    def retry_later(self, sha256: str, error: str, now: float | None = None) -> float:
        now = time.time() if now is None else now
        row = self.db.execute("SELECT attempts FROM files WHERE sha256=?", (sha256,)).fetchone()
        attempts = (row["attempts"] if row else 0) + 1
        nxt = now + backoff_seconds(attempts)
        self.db.execute(
            "UPDATE files SET attempts=?, next_attempt_at=?, last_error=?, updated_at=? WHERE sha256=?",
            (attempts, nxt, error, now, sha256))
        self.db.commit()
        return nxt

    def counts(self) -> dict[str, int]:
        return {r[0]: r[1] for r in self.db.execute("SELECT state, COUNT(*) FROM files GROUP BY state")}


def _item(r: sqlite3.Row) -> Item:
    return Item(r["sha256"], r["path"], r["size"], r["state"], r["attempts"], r["next_attempt_at"],
                r["job_id"], r["last_error"])
