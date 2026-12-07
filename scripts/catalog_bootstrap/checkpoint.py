"""Resumable progress: one JSON line per researched part, appended and flushed as it finishes."""
from __future__ import annotations

import json
import os
from pathlib import Path

# Outcomes a resume skips. "failed" is retried.
DONE_OUTCOMES = frozenset({"proposed", "queued_unverified", "nothing_found", "no_sources"})


class Checkpoint:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def exists(self) -> bool:
        return self.path.is_file() and self.path.stat().st_size > 0

    def records(self) -> list[dict]:
        if not self.path.is_file():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:  # a line torn by a crash mid-write
                continue
            if isinstance(rec, dict) and rec.get("key"):
                out.append(rec)
        return out

    def load(self) -> dict[str, dict]:
        """Latest record per part key."""
        return {r["key"]: r for r in self.records()}

    def done_keys(self) -> set[str]:
        return {k for k, r in self.load().items() if r.get("outcome") in DONE_OUTCOMES}

    def total_spent_usd(self) -> float:
        return sum(float(r.get("cost_usd") or 0.0) for r in self.records())

    def append(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
