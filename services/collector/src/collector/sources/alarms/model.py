"""One alarm event and the column mapping that turns journal rows into events (brief 282). Read-only.

An alarm journal row is one *event*: an alarm was raised, acknowledged or cleared. Events are append-only and
identified by (source, key, kind, ts), so a re-read after a restart or a window overlap is harmless: the cloud
stores each event once. Occurrences (raise -> ack -> clear) are folded from events later (store.alarm_rules).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional, Sequence

from collector.errors import CollectorConfigError
from collector.sources.base import utc

KINDS = ("raised", "acked", "cleared")
MAX_TEXT = 300
MAX_KEY = 200


@dataclass(frozen=True, slots=True)
class AlarmEvent:
    source: str                  # ignition | factorytalk | wincc | opcua_ac | csv
    key: str                     # what ties raise, ack and clear together (event id, alarm name)
    kind: str                    # raised | acked | cleared
    ts: datetime                 # UTC, aware
    text: str = ""               # the alarm text the operator saw
    severity: Optional[int] = None
    area: str = ""               # the source's own asset / area / tag text, used to match a machine

    @property
    def event_id(self) -> str:
        """Stable id of this event: the same row read twice gives the same id."""
        raw = f"{self.source}|{self.key}|{self.kind}|{self.ts.isoformat()}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]

    def to_payload(self) -> dict[str, Any]:
        return {"event_id": self.event_id, "source": self.source, "key": self.key, "kind": self.kind,
                "ts": self.ts.isoformat(), "text": self.text, "severity": self.severity, "area": self.area}


@dataclass(frozen=True)
class AlarmSpec:
    """Which column holds what. Names are matched case-insensitively against the query's / file's headers.

    Event rows (one row per event):  key, ts, state (+ `state_map`: the source's state value -> raised | acked | cleared)
    Occurrence rows (one row per alarm): key, raised, acked, cleared timestamps (acked and cleared may be empty)
    """
    source: str
    text: str = "text"
    key: str = "key"
    ts: str = "ts"
    state: Optional[str] = "state"
    state_map: Mapping[str, str] = field(default_factory=dict)
    raised: Optional[str] = None
    acked: Optional[str] = None
    cleared: Optional[str] = None
    severity: Optional[str] = None
    area: Optional[str] = None

    def __post_init__(self) -> None:
        for v in self.state_map.values():
            if v not in KINDS:
                raise CollectorConfigError(f"state_map values must be one of {KINDS}, got {v!r}")
        if not self.raised and not (self.state and self.state_map):
            raise CollectorConfigError("the spec needs either a state column with a state_map, or a raised column")


def _norm_state(v: Any) -> str:
    return str(v).strip().casefold() if v is not None else ""


def _severity(v: Any) -> Optional[int]:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def rows_to_events(headers: Sequence[str], rows: Sequence[Sequence[Any]], spec: AlarmSpec) -> list[AlarmEvent]:
    """Journal rows -> events. Rows that cannot be read (no time, unknown state, no key) are skipped, never guessed."""
    idx = {str(h).strip().casefold(): i for i, h in enumerate(headers)}

    def col(name: Optional[str]) -> Optional[int]:
        return idx.get(name.casefold()) if name else None

    def need(name: Optional[str], what: str) -> int:
        i = col(name)
        if i is None:
            raise CollectorConfigError(f"the alarm journal has no {what} column {name!r}", details={"have": sorted(idx)})
        return i

    key_i, text_i = col(spec.key), col(spec.text)
    sev_i, area_i = col(spec.severity), col(spec.area)
    occurrence = bool(spec.raised)
    if occurrence:
        need(spec.raised, "raised")
        times = [("raised", need(spec.raised, "raised")), ("acked", col(spec.acked)), ("cleared", col(spec.cleared))]
    else:
        ts_i, state_i = need(spec.ts, "time"), need(spec.state, "state")
        smap = {_norm_state(k): v for k, v in spec.state_map.items()}
    out: list[AlarmEvent] = []
    for n, r in enumerate(rows):
        text = str(r[text_i]).strip()[:MAX_TEXT] if text_i is not None and r[text_i] is not None else ""
        raw_key = r[key_i] if key_i is not None else None
        key = str(raw_key).strip()[:MAX_KEY] if raw_key not in (None, "") else ""
        sev = _severity(r[sev_i]) if sev_i is not None else None
        area = str(r[area_i]).strip()[:MAX_KEY] if area_i is not None and r[area_i] is not None else ""
        if occurrence:
            raised = utc(r[times[0][1]])
            if raised is None:
                continue
            key = key or f"{text}@{raised.isoformat()}"
            for kind, i in times:
                ts = utc(r[i]) if i is not None else None
                if ts is not None:
                    out.append(AlarmEvent(spec.source, key, kind, ts, text, sev, area))
        else:
            ts, kind = utc(r[ts_i]), smap.get(_norm_state(r[state_i]))
            if ts is None or kind is None or not (key or text):
                continue
            out.append(AlarmEvent(spec.source, key or text, kind, ts, text, sev, area))
    return out


__all__ = ["AlarmEvent", "AlarmSpec", "KINDS", "rows_to_events"]
