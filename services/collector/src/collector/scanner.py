"""Folder scanning, stable-file detection and hashing. Opens source files read-only; never moves or edits them."""
from __future__ import annotations

import fnmatch
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


def matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def iter_candidates(folders: list[Path], patterns: list[str]) -> Iterator[Path]:
    for folder in folders:
        try:
            entries = sorted(Path(folder).rglob("*"))
        except OSError:
            continue
        for p in entries:
            if p.is_file() and matches(p.name, patterns):
                yield p


def sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:  # read-only
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


@dataclass
class _Seen:
    size: int
    mtime_ns: int
    since: float


class StabilityTracker:
    """A file is stable once its (size, mtime) has not changed for `stable_seconds`.

    Debounces exports that are still being written. Time is passed in so tests need no sleeps.
    """

    def __init__(self, stable_seconds: float) -> None:
        self.stable_seconds = stable_seconds
        self._seen: dict[str, _Seen] = {}

    def observe(self, path: Path, now: float) -> bool:
        try:
            st = path.stat()
        except OSError:
            self._seen.pop(str(path), None)
            return False
        key = str(path)
        prev = self._seen.get(key)
        if prev is None or prev.size != st.st_size or prev.mtime_ns != st.st_mtime_ns:
            self._seen[key] = _Seen(st.st_size, st.st_mtime_ns, now)
            return self.stable_seconds == 0 and prev is not None
        return now - prev.since >= self.stable_seconds

    def forget(self, path: Path) -> None:
        self._seen.pop(str(path), None)
