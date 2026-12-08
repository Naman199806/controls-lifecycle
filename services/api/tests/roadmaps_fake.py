"""In-memory stand-in for store.roadmaps (same transitions and errors) and a synthetic line loader.
Shared by route and e2e tests. The real repository is covered in packages/store/tests/test_roadmaps_db.py."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

import store
from store import roadmaps as real
from store.errors import StoreInvalidInput, StoreInvalidTransition


def _now():
    return datetime.now(timezone.utc)


class FakeRoadmaps:
    DECISIONS = real.DECISIONS

    def __init__(self, db):
        self.db = db
        self.maps: dict[UUID, tuple[str, real.Roadmap]] = {}
        self.est: dict[tuple[UUID, str], real.Estimate] = {}
        self.sc: dict[UUID, tuple[str, real.Scenario]] = {}
        self.appr: dict[UUID, list[real.Approval]] = {}
        self.links: dict[UUID, list[real.SuccessorPart]] = {}

    def _map(self, s, rid):
        got = self.maps.get(rid)
        if got is None or got[0] != s.tenant_id:
            raise store.StoreNotFound(f"roadmap {rid} not found")
        return got[1]

    def get_for_line(self, s, line_id):
        return next((r for t, r in self.maps.values() if t == s.tenant_id and str(r.line_id) == str(line_id)), None)

    def get(self, s, rid):
        return self._map(s, rid)

    def get_or_create(self, s, line_id):
        got = self.get_for_line(s, line_id)
        if got:
            return got
        self.db.get(s, "line", line_id)
        r = real.Roadmap(id=uuid4(), line_id=line_id, created_at=_now(), updated_at=_now())
        self.maps[r.id] = (s.tenant_id, r)
        return r

    def set_estimate(self, s, rid, key, *, cost=None, extra_cost=None, downtime_hours=None, note=None):
        for name, p in (("cost", cost), ("extra_cost", extra_cost), ("downtime_hours", downtime_hours)):
            real._check_pair(name, p)
        self._map(s, rid)
        e = real.Estimate(package_key=key, cost=cost, extra_cost=extra_cost, downtime_hours=downtime_hours, note=note,
                          updated_by=UUID(s.user_id), updated_at=_now())
        self.est[(rid, key)] = e
        return e

    def clear_estimate(self, s, rid, key):
        self._map(s, rid)
        return self.est.pop((rid, key), None) is not None

    def estimates(self, s, rid):
        if rid not in self.maps or self.maps[rid][0] != s.tenant_id:
            return []
        return sorted((e for (r, _), e in self.est.items() if r == rid), key=lambda e: e.package_key)

    def _sc(self, s, sid):
        got = self.sc.get(sid)
        if got is None or got[0] != s.tenant_id:
            raise store.StoreNotFound(f"roadmap scenario {sid} not found")
        return got[1]

    def _put(self, s, sc):
        self.sc[sc.id] = (s.tenant_id, sc)
        return sc

    def create_scenario(self, s, rid, *, name, inputs, result, calculator_version):
        real._check_scenario(name, calculator_version)
        r = self._map(s, rid)
        sc = real.Scenario(id=uuid4(), roadmap_id=rid, line_id=r.line_id, name=name, status="draft", inputs=inputs,
                           result=result, calculator_version=calculator_version, summary=None, summary_model=None,
                           summary_cites=[], created_by=UUID(s.user_id), created_at=_now(), updated_at=_now())
        return self._put(s, sc)

    def get_scenario(self, s, sid):
        return self._sc(s, sid)

    def list_scenarios(self, s, rid):
        return sorted((x for t, x in self.sc.values() if t == s.tenant_id and x.roadmap_id == rid),
                      key=lambda x: x.created_at)

    def update_scenario(self, s, sid, *, name, inputs, result, calculator_version):
        cur = self._sc(s, sid)
        if cur.status != "draft":
            raise StoreInvalidTransition(f"a {cur.status} scenario cannot change; withdraw it to draft first")
        return self._put(s, replace(cur, name=name, inputs=inputs, result=result, calculator_version=calculator_version,
                                    summary=None, summary_model=None, summary_cites=[], updated_at=_now()))

    def set_result(self, s, sid, *, result, calculator_version):
        cur = self._sc(s, sid)
        if cur.status != "draft":
            raise StoreInvalidTransition("decided")
        return self._put(s, replace(cur, result=result, calculator_version=calculator_version, summary=None,
                                    summary_model=None, summary_cites=[]))

    def set_summary(self, s, sid, *, text, model, cites):
        cur = self._sc(s, sid)
        return self._put(s, replace(cur, summary=text, summary_model=model, summary_cites=list(cites)))

    def delete_scenario(self, s, sid):
        cur = self._sc(s, sid)
        if cur.status == "approved":
            raise StoreInvalidTransition("an approved scenario cannot be deleted; withdraw it first")
        del self.sc[sid]
        return True

    def decide(self, s, sid, decision, *, note=None):
        if decision not in real.DECISIONS:
            raise StoreInvalidInput("bad decision")
        cur = self._sc(s, sid)
        frm, to = real.DECISIONS[decision]
        allowed = (frm,) if isinstance(frm, str) else frm
        if cur.status not in allowed:
            raise StoreInvalidTransition(f"a {cur.status} scenario cannot be {decision}")
        self.appr.setdefault(sid, []).append(real.Approval(id=uuid4(), decision=decision, note=note,
                                                           decided_by=UUID(s.user_id), decided_at=_now()))
        return self._put(s, replace(cur, status=to, updated_at=_now()))

    def approvals(self, s, sid):
        self._sc(s, sid)
        return list(self.appr.get(sid, []))

    def plant_lines(self, s, plant_id):
        self.db.get(s, "plant", plant_id)
        out = []
        for ln in self.db.visible(s, "line", plant_id=plant_id):
            rm = self.get_for_line(s, ln.id)
            chosen, n = None, 0
            if rm:
                mine = [x for x in self.list_scenarios(s, rm.id)]
                n = len(mine)
                live = [x for x in mine if x.status != "rejected"]
                chosen = next((x for x in reversed(live) if x.status == "approved"), live[-1] if live else None)
            out.append(real.PlantLine(line_id=ln.id, line_name=ln.name, roadmap_id=rm.id if rm else None,
                                      scenario=chosen, scenarios=n))
        return out

    def link(self, from_part_id, to_part_id, *, manufacturer, catalog_number, kind, source_url, series=None):
        """A catalog successor link (shared catalog data, like successor_link)."""
        self.links.setdefault(from_part_id, []).append(real.SuccessorPart(
            from_part_id=from_part_id, to_part_id=to_part_id, manufacturer=manufacturer,
            catalog_number=catalog_number, series=series, kind=kind, source_url=source_url))

    def successor_parts(self, s, part_ids):
        return {p: list(self.links[p]) for p in dict.fromkeys(part_ids) if p in self.links}
