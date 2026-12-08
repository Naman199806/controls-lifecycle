"""In-memory stand-in for store.live (brief 85), on top of v3_harness.FakeDB and process_fake.

Reuses the real dataclasses and input validation, and writes samples into the FakeProcessParams series so
the process routes (brief 77) see live values. Downtime rows follow the same open/close rules as the real
repository; the SQL, locking and RLS are covered by packages/store/tests/test_live_db.py.
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
from uuid import UUID

import store
import store.live as real
from store.errors import StoreInvalidInput, StoreNotFound


def _now():
    return datetime.now(timezone.utc)


class FakeLive:
    KINDS = real.KINDS
    STATES = real.STATES
    SampleIn = real.SampleIn
    StateEventIn = real.StateEventIn
    MAX_SAMPLES_PER_CALL = real.MAX_SAMPLES_PER_CALL
    MAX_EVENTS_PER_CALL = real.MAX_EVENTS_PER_CALL

    def __init__(self, db, process):
        self.db = db
        self.process = process
        self.sources: dict[UUID, tuple[str, real.LiveSource]] = {}
        self.downtime: list[dict] = []       # {tenant, machine_id, line_id, source, started_at, ended_at, ...}

    def _check_kind(self, kind):
        if kind not in real.KINDS:
            raise StoreInvalidInput("bad source", details={"field": "source"})

    def _source(self, s, kind, machine_id) -> real.LiveSource:
        self._check_kind(kind)
        self.db.get(s, "machine", machine_id)
        for t, src in self.sources.values():
            if t == s.tenant_id and str(src.machine_id) == str(machine_id) and src.kind == kind:
                return src
        src = real.LiveSource(id=real.uuid7(), kind=kind, machine_id=UUID(str(machine_id)), tag_map={},
                              last_seen=None, sample_count=0, event_count=0, state=None, state_since=None,
                              state_reason_code=None, state_reason_text=None, created_at=_now())
        return self._put(s, src)

    def _put(self, s, src):
        self.sources[src.id] = (s.tenant_id, src)
        return src

    def ensure_source(self, s, kind, machine_id):
        return self._source(s, kind, machine_id)

    def get_source(self, s, source_id):
        got = self.sources.get(UUID(str(source_id)))
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound("live source not found")
        return got[1]

    def list_sources(self, s, *, machine_id=None, cursor=None, limit=None):
        items = sorted((src for t, src in self.sources.values() if t == s.tenant_id
                        and (machine_id is None or str(src.machine_id) == str(machine_id))), key=lambda x: x.id)
        return self.db.page(items, cursor, limit)

    def save_samples(self, s, kind, machine_id, samples, *, max_samples=real.MAX_SAMPLES_PER_PARAMETER):
        self._check_kind(kind)
        clean = real._clean_samples(samples)
        src = self._source(s, kind, machine_id)
        first = {}
        for x in clean:
            first.setdefault((x.tag, x.ts), x)
        ids, accepted, tag_map = {}, 0, dict(src.tag_map)
        for x in first.values():
            p = self.process._ensure(s, machine_id, x.tag, x.unit)
            ids[x.tag] = p.id
            data = self.process.samples.setdefault(p.id, {})
            if x.ts not in data:
                data[x.ts] = x.value
                accepted += 1
            if x.tag not in tag_map or (x.unit and not tag_map[x.tag]):
                tag_map[x.tag] = x.unit
        for pid in set(ids.values()):
            data = self.process.samples[pid]
            for ts in sorted(data)[:-max_samples]:
                del data[ts]
            self.process._refresh(s, pid)
        src = self._put(s, dataclasses.replace(src, tag_map=tag_map, sample_count=src.sample_count + accepted,
                                               last_seen=_now()))
        return real.SamplesResult(source_id=src.id, received=len(clean), accepted=accepted,
                                  duplicates=len(clean) - accepted, parameters=ids, last_seen=src.last_seen)

    def _open(self, s, kind, machine_id):
        for ev in self.downtime:
            if ev["tenant"] == s.tenant_id and ev["machine_id"] == str(machine_id) and ev["source"] == kind \
                    and ev["is_open"]:
                return ev
        return None

    def save_events(self, s, kind, machine_id, events):
        self._check_kind(kind)
        clean = real._clean_events(events)
        src = self._source(s, kind, machine_id)
        line_id = self.db.get(s, "machine", machine_id).line_id
        state, since, code, text = src.state, src.state_since, src.state_reason_code, src.state_reason_text
        opened = closed = ignored = 0
        for e in clean:
            if since is not None and (e.ts < since or (e.ts == since and e.state == state)):
                ignored += 1
                continue
            if e.state == state and not (e.state in real.STOP_STATES and e.reason_code and e.reason_code != code):
                ignored += 1
                continue
            open_ev = self._open(s, kind, machine_id)
            if open_ev is not None:
                open_ev.update(ended_at=max(open_ev["started_at"], e.ts), is_open=False)
                closed += 1
            if e.state in real.STOP_STATES:
                self.downtime.append(dict(
                    id=real.uuid7(), tenant=s.tenant_id, machine_id=str(machine_id), line_id=str(line_id),
                    source=kind, started_at=e.ts, ended_at=e.ts, reason_code=e.reason_code,
                    reason_text=e.reason_text or e.state, live_state=e.state, is_open=True, planned=False))
                opened += 1
            state, since, code, text = e.state, e.ts, e.reason_code, e.reason_text
        src = self._put(s, dataclasses.replace(
            src, state=state, state_since=since, state_reason_code=code, state_reason_text=text,
            event_count=src.event_count + len(clean) - ignored, last_seen=_now()))
        return real.EventsResult(source_id=src.id, received=len(clean), opened=opened, closed=closed,
                                 ignored=ignored, state=state, last_seen=src.last_seen)


def install_fake_live(monkeypatch, db, process) -> FakeLive:
    fake = FakeLive(db, process)
    monkeypatch.setattr(store, "live", fake, raising=False)
    return fake
