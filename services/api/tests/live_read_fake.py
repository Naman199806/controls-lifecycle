"""In-memory stand-in for the read side of `store.live` used by `api.routes.live` (brief 86).

Write side mirrors the collector upload shape owned by brief 85:
  record_samples(s, source, machine_id, samples)  -> process_sample via store.process_params (param by tag)
  record_events(s, source, machine_id, events)    -> stopped / faulted open a downtime event, running closes it
Read side is what `api.routes.live` needs (the contract asked of 85 in the PR's integration notes):
  machine_states(s, machine_ids)            -> {machine_id: LiveState}
  downtime_between(s, machine_ids, a, b)    -> [LiveDowntime] overlapping [a, b], open ones with ended_at None
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID, uuid4

import store
import store.process_params as real


@dataclass(frozen=True)
class LiveState:
    machine_id: UUID
    state: str
    since: datetime
    reason_code: Optional[str]
    reason_text: Optional[str]
    source: Optional[str]
    last_seen: Optional[datetime]


@dataclass(frozen=True)
class LiveDowntime:
    machine_id: UUID
    state: str
    started_at: datetime
    ended_at: Optional[datetime]
    reason_code: Optional[str]
    reason_text: Optional[str]


def _ts(v) -> datetime:
    return v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))


class FakeLive:
    def __init__(self, db, process):
        self.db = db
        self.process = process
        self.states: dict[tuple[str, UUID], LiveState] = {}
        self.downtime: list[tuple[str, LiveDowntime]] = []
        self.last_seen: dict[tuple[str, UUID], datetime] = {}

    # ---- write side (brief 85 shape) ---------------------------------------------------------

    def _seen(self, s, machine_id: UUID, ts: datetime, source: str) -> None:
        key = (s.tenant_id, machine_id)
        if key not in self.last_seen or ts > self.last_seen[key]:
            self.last_seen[key] = ts
        if key in self.states:
            self.states[key] = dataclasses.replace(self.states[key], last_seen=self.last_seen[key], source=source)

    def record_samples(self, s, source: str, machine_id, samples: list[dict]) -> int:
        machine_id = UUID(str(machine_id))
        self.db.get(s, "machine", machine_id)          # 404 across tenants
        n = 0
        for x in samples:
            p = self.process._ensure(s, machine_id, x["tag"], x.get("unit"))
            self.process.samples.setdefault(p.id, {})[_ts(x["ts"])] = float(x["value"])
            self.process._refresh(s, p.id)
            self._seen(s, machine_id, _ts(x["ts"]), source)
            n += 1
        return n

    def record_events(self, s, source: str, machine_id, events: list[dict]) -> int:
        machine_id = UUID(str(machine_id))
        self.db.get(s, "machine", machine_id)
        for e in sorted(events, key=lambda e: _ts(e["ts"])):
            ts, state = _ts(e["ts"]), e["state"]
            key = (s.tenant_id, machine_id)
            # close any open downtime for this machine
            for i, (t, d) in enumerate(self.downtime):
                if t == s.tenant_id and d.machine_id == machine_id and d.ended_at is None:
                    self.downtime[i] = (t, dataclasses.replace(d, ended_at=ts))
            if state in ("stopped", "faulted"):
                self.downtime.append((s.tenant_id, LiveDowntime(machine_id, state, ts, None, e.get("reason_code"),
                                                                e.get("reason_text"))))
            self.states[key] = LiveState(machine_id, state, ts, e.get("reason_code"), e.get("reason_text"), source,
                                         None)
            self._seen(s, machine_id, ts, source)
        return len(events)

    # ---- read side (contract asked of brief 85) ----------------------------------------------

    def machine_states(self, s, machine_ids):
        ids = {UUID(str(m)) for m in machine_ids}
        return {m: st for (t, m), st in self.states.items() if t == s.tenant_id and m in ids}

    def downtime_between(self, s, machine_ids, start, end):
        ids = {UUID(str(m)) for m in machine_ids}
        return sorted((d for t, d in self.downtime if t == s.tenant_id and d.machine_id in ids
                       and d.started_at < end and (d.ended_at is None or d.ended_at > start)),
                      key=lambda d: d.started_at)


def install_fake_live(monkeypatch, db, process) -> FakeLive:
    fake = FakeLive(db, process)
    monkeypatch.setattr(store, "live", fake, raising=False)
    return fake


__all__ = ["FakeLive", "LiveDowntime", "LiveState", "install_fake_live", "real"]
