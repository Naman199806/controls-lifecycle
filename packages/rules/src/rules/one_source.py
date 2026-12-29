"""One source at a time (brief 373): what a page says about where its numbers come from. No I/O, no AI.

**Which source counts** is decided in one place, the database (migration ``0373_one_source.sql``), so that every
reader gets the same rows: for a line and a stretch of time one source counts. Live where it was read; the export
where it was not; never both, never an average. A person may choose the export for a stretch. Repairs from the
maintenance system are another kind of record (``rules.downtime``).

This module only puts the counted pieces in order, so a page can say where the source changes inside a period.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Sequence

LIVE, EXPORT, BOTH, NONE = "live", "export", "both", "none"


@dataclass(frozen=True)
class Stretch:
    source: str                 # live | export
    start: datetime
    end: datetime
    chosen: bool = False        # a person chose the export for (part of) it


@dataclass(frozen=True)
class Sources:
    source: str                 # live | export | both | none
    stretches: tuple[Stretch, ...]


def describe(pieces: Iterable[tuple[str, datetime, datetime]],
             chosen: Sequence[tuple[datetime, datetime]] = ()) -> Sources:
    """``pieces`` are (source, start, end) of what counts in the period, in any order. Pieces of one source that follow
    each other are one stretch, whatever time without rows lies between them: the text says where the source
    *changes*."""
    joined: list[list] = []
    for source, a, b in sorted(pieces, key=lambda p: (p[1], p[2])):
        if joined and joined[-1][0] == source:
            joined[-1][2] = max(joined[-1][2], b)
        else:
            joined.append([source, a, b])
    out = tuple(Stretch(source, a, b, source == EXPORT and any(x < b and y > a for x, y in chosen))
                for source, a, b in joined)
    got = {x.source for x in out}
    return Sources(BOTH if len(got) == 2 else next(iter(got), NONE), out)


__all__ = ["BOTH", "EXPORT", "LIVE", "NONE", "Sources", "Stretch", "describe"]
