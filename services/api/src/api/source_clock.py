"""Working numbers out with a source's clock correction (brief 366).

``Corrected`` wraps the connections store: what it reads has the correction added, so the rules see the plant's true
times. Nothing is written back to the raw values, and each value keeps its own time for the trace.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional, Sequence
from uuid import UUID

from rules.source_clock import Correction


@dataclass(frozen=True)
class Read:
    address: str
    ts: datetime                 # corrected
    value: Any
    stored: datetime             # as the source sent it


def of(row: Any) -> Optional[Correction]:
    return None if row is None else Correction(seconds=row.seconds, from_ts=row.from_ts, until_ts=row.until_ts)


class Corrected:
    def __init__(self, st: Any, fix: Correction) -> None:
        self._st, self.fix = st, fix
        self._reach = timedelta(seconds=abs(fix.seconds))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._st, name)

    def _read(self, r: Any) -> Read:
        return Read(r.address, self.fix.apply(r.ts), r.value, r.ts)

    def signals_between(self, s: Any, cid: UUID, start: datetime, end: datetime, *,
                        addresses: Optional[Sequence[str]] = None) -> list[Read]:
        got = [self._read(r) for r in self._st.signals_between(s, cid, start - self._reach, end + self._reach,
                                                              addresses=addresses)]
        return sorted((r for r in got if start <= r.ts < end), key=lambda r: (r.ts, r.address))

    def last_before(self, s: Any, cid: UUID, at: datetime, addresses: Sequence[str]) -> list[Read]:
        """The newest value of each address before `at` in corrected time. Values within the correction's reach of
        `at` may land either side, so they are read and sorted here."""
        near = [self._read(r) for r in self._st.last_before(s, cid, at - self._reach, addresses)]
        near += [self._read(r) for r in self._st.signals_between(s, cid, at - self._reach, at + self._reach,
                                                                addresses=addresses)]
        # an ended or newly started correction leaves a boundary where own time and corrected time cross
        for edge in (self.fix.from_ts, self.fix.until_ts):
            if edge is not None and edge < at - self._reach:
                near += [self._read(r) for r in self._st.last_before(s, cid, edge, addresses)]
        best: dict[str, Read] = {}
        for r in near:
            if r.ts < at and (r.address not in best or r.ts > best[r.address].ts):
                best[r.address] = r
        return sorted(best.values(), key=lambda r: (r.ts, r.address))

    def gaps_between(self, s: Any, cid: UUID, start: datetime, end: datetime) -> list[Any]:
        from dataclasses import replace

        got = [replace(g, start=self.fix.apply(g.start), end=self.fix.apply(g.end))
               for g in self._st.gaps_between(s, cid, start - self._reach, end + self._reach)]
        return [g for g in got if g.end > start and g.start < end and g.end > g.start]

    def last_signal_at(self, s: Any, cid: UUID) -> Optional[datetime]:
        t = self._st.last_signal_at(s, cid)
        return None if t is None else self.fix.apply(t)

    def source_lag(self, s: Any, cid: UUID, since: datetime, enough: Optional[float] = None) -> Optional[float]:
        taken = self.fix.seconds if self.fix.until_ts is None else 0.0
        lag = self._st.source_lag(s, cid, since - self._reach, None if enough is None else enough + taken)
        return None if lag is None else lag - taken


__all__ = ["Corrected", "Read", "of"]
