"""Machine state derived at the edge by fixed rules (brief 283). No model, no learning: the same inputs always give the
same state, and every rule is on this page.

Inputs per machine are booleans read from mapped signals: running, fault, starved (waiting for upstream product) and
blocked (downstream is full). The raw state for one reading:

    fault                      -> stopped        (the fault code travels as its own signal)
    running                    -> running
    not running and blocked    -> blocked
    not running and starved    -> starved
    otherwise                  -> stopped

Debounce: a new state only becomes the machine's state once it has held for `debounce_s`, and it is stamped with the
moment it started, not the moment it was confirmed. A stop that comes back inside the debounce is a MICRO-STOP: it
never flips the state, but it is counted (`micro_stops`) and its seconds added (`micro_stop_seconds`), both as running
totals, so nothing is lost and a dropped sample cannot make a total go backwards.

Output is a list of `Value`s on addresses `edge/<machine>/state`, `edge/<machine>/micro_stops` and
`edge/<machine>/micro_stop_seconds`; they go through the same buffer and uplink as every other signal. Read-only
toward plant systems: this reads values, it never writes anywhere.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from collector.sources.base import Value

STATES = ("running", "stopped", "starved", "blocked")


def raw_state(*, running: bool, fault: bool = False, starved: bool = False, blocked: bool = False) -> str:
    if fault:
        return "stopped"
    if running:
        return "running"
    if blocked:
        return "blocked"
    if starved:
        return "starved"
    return "stopped"


class EdgeStateDeriver:
    def __init__(self, machine: str, *, debounce_s: float = 5.0) -> None:
        if debounce_s < 0:
            raise ValueError("debounce_s must be 0 or more")
        self.machine = machine
        self.debounce_s = debounce_s
        self.state: Optional[str] = None
        self.micro_stops = 0
        self.micro_stop_seconds = 0.0
        self._pending: Optional[tuple[str, datetime]] = None       # candidate state and when it started
        self._episode: Optional[datetime] = None                    # start of a non-running stretch while "running"

    def _addr(self, what: str) -> str:
        return f"edge/{self.machine}/{what}"

    def _commit(self, state: str, at: datetime) -> list[Value]:
        self.state = state
        self._pending = None
        self._episode = None
        return [Value(self._addr("state"), state, at)]

    def _settle(self, ts: datetime) -> list[Value]:
        if self._pending and self._pending[0] != self.state and (ts - self._pending[1]).total_seconds() >= self.debounce_s:
            return self._commit(*self._pending)
        return []

    def tick(self, ts: datetime) -> list[Value]:
        """Time passing with no new reading: a candidate state that has now held long enough becomes the state."""
        return self._settle(ts)

    def update(self, ts: datetime, *, running: bool, fault: bool = False, starved: bool = False,
               blocked: bool = False) -> list[Value]:
        raw = raw_state(running=running, fault=fault, starved=starved, blocked=blocked)
        if self.state is None:                                      # first reading: no history to debounce against
            return self._commit(raw, ts)
        out = self._settle(ts)
        if raw == self.state:
            if self._episode is not None:                           # came back inside the debounce: a micro-stop
                secs = (ts - self._episode).total_seconds()
                self.micro_stops += 1
                self.micro_stop_seconds += secs
                out += [Value(self._addr("micro_stops"), self.micro_stops, ts),
                        Value(self._addr("micro_stop_seconds"), round(self.micro_stop_seconds, 3), ts)]
            self._pending = self._episode = None
            return out
        if self._pending is None or self._pending[0] != raw:
            self._pending = (raw, ts)
            if self.state == "running" and self._episode is None:
                self._episode = ts
        out += self._settle(ts)                                     # debounce of 0 commits at once
        return out


__all__ = ["EdgeStateDeriver", "STATES", "raw_state"]
