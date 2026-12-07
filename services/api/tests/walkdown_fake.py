"""In-memory stand-in for store.walkdowns, on top of v3_harness.FakeDB (per-tenant rows).

Reuses the real validator and dataclasses so routes see the same rules and shapes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import store
import store.walkdowns as real
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


class FakeWalkdowns:
    validate = staticmethod(real.validate)
    uuid7 = staticmethod(real.uuid7)
    ObservationIn = real.ObservationIn
    MAX_BATCH = real.MAX_BATCH

    def __init__(self, db):
        self.db = db
        self.walks: dict[UUID, tuple[str, dict]] = {}
        self.obs: dict[UUID, tuple[str, real.Observation]] = {}

    def _w(self, s, wid) -> dict:
        hit = self.walks.get(UUID(str(wid)))
        if not hit or hit[0] != s.tenant_id:
            raise StoreNotFound(f"walkdown {wid} not found")
        return hit[1]

    def _out(self, w) -> real.Walkdown:
        n = sum(1 for _, o in self.obs.values() if o.walkdown_id == w["id"])
        return real.Walkdown(observation_count=n, **w)

    def get(self, s, wid):
        return self._out(self._w(s, wid))

    def start(self, s, machine_id, *, walkdown_id=None):
        self.db.get(s, "machine", machine_id)
        wid = UUID(str(walkdown_id)) if walkdown_id else real.uuid7()
        if wid not in self.walks:
            self.walks[wid] = (s.tenant_id, dict(
                id=wid, machine_id=UUID(str(machine_id)), status="open", started_by=UUID(str(s.user_id)),
                started_at=datetime.now(timezone.utc), finished_at=None))
        w = self._w(s, wid)
        if str(w["machine_id"]) != str(machine_id):
            raise StoreInvalidInput("walkdown id already used for another machine", details={"field": "id"})
        return self._out(w)

    def finish(self, s, wid):
        w = self._w(s, wid)
        if w["status"] == "open":
            w.update(status="finished", finished_at=datetime.now(timezone.utc))
        return self._out(w)

    def list(self, s, machine_id=None, cursor=None, limit=None):
        rows = [self._out(w) for t, w in self.walks.values() if t == s.tenant_id
                and (machine_id is None or str(w["machine_id"]) == str(machine_id))]
        return self.db.page(sorted(rows, key=lambda w: str(w.id)), cursor, limit)

    def record(self, s, wid, observations):
        batch = {}
        for o in observations:
            real.validate(o)
            batch.setdefault(o.id, o)
        if len(batch) > real.MAX_BATCH:
            raise StoreInvalidInput("too many", details={"field": "observations"})
        w = self._w(s, wid)
        new = [o for o in batch.values() if o.id not in self.obs]
        if new and w["status"] != "open":
            raise StoreInvalidTransition("walkdown is finished")
        machine_devices = {str(r.id) for r in self.db.visible(s, "device", machine_id=w["machine_id"])}
        for o in new:
            if o.device_id is not None and str(o.device_id) not in machine_devices:
                raise StoreInvalidInput("device is not on this walkdown's machine", details={"field": "device_id"})
        for o in new:
            base = series = None
            if o.seen_catalog_number:
                from parser import normalize_catalog_number
                base, series = normalize_catalog_number(o.seen_catalog_number)
            self.obs[o.id] = (s.tenant_id, real.Observation(
                id=o.id, walkdown_id=w["id"], kind=o.kind, origin=o.origin, device_id=o.device_id,
                seen_catalog_number=o.seen_catalog_number, seen_catalog_base=base, seen_series=series,
                device_name=o.device_name, cabinet=o.cabinet, spares_on_shelf=o.spares_on_shelf, note=o.note,
                confidence=o.confidence, observed_by=UUID(str(s.user_id)), observed_at=o.observed_at,
                recorded_at=datetime.now(timezone.utc)))
        accepted = [o.id for o in new]
        return real.RecordResult(accepted=accepted, duplicates=[i for i in batch if i not in accepted])

    def list_observations(self, s, wid, cursor=None, limit=None):
        self._w(s, wid)
        rows = [o for t, o in self.obs.values() if t == s.tenant_id and o.walkdown_id == UUID(str(wid))]
        return self.db.page(rows, cursor, limit)

    def latest_for_device(self, s, device_id, limit=20):
        rows = [o for t, o in self.obs.values() if t == s.tenant_id and str(o.device_id) == str(device_id)]
        return sorted(rows, key=lambda o: o.observed_at, reverse=True)[:limit]


def install_fake_walkdowns(monkeypatch, db) -> FakeWalkdowns:
    fake = FakeWalkdowns(db)
    monkeypatch.setattr(store, "walkdowns", fake, raising=False)
    return fake
