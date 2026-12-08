"""In-memory stand-in for store.machine_tags, on top of v3_harness.FakeDB (per-tenant rows).

Reuses the real validation, content hash and dataclasses so routes see the same rules and shapes. The real store
(SQL, RLS) is covered by packages/store/tests/test_machine_tags_db.py and services/api/tests/test_floor_db.py.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import store
import store.machine_tags as real
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def _now() -> datetime:
    return datetime.now(timezone.utc)


class FakeMachineTags:
    LogIn = real.LogIn
    MAX_BATCH = real.MAX_BATCH

    def __init__(self, db):
        self.db = db
        self.tags: list[tuple[str, dict]] = []
        self.logs: list[tuple[str, real.Log, str]] = []      # (tenant, log, content hash)
        self.extras: dict[str, dict] = {}                    # machine id -> faults/fixes/spares/sops for the card

    # ---- labels
    def _machine(self, s, mid):
        return self.db.get(s, "machine", mid)

    def _tag(self, t: dict) -> real.Tag:
        return real.Tag(**t)

    def _live(self, s, mid):
        for tenant, t in self.tags:
            if tenant == s.tenant_id and str(t["machine_id"]) == str(mid) and not t["revoked"]:
                return t
        return None

    def _new(self, s, m) -> dict:
        t = dict(id=real.uuid7(), machine_id=m.id, machine_name=m.name, token=real.new_token(), printed_at=None,
                 revoked=False, revoked_at=None, created_at=_now())
        self.tags.append((s.tenant_id, t))
        return t

    def issue(self, s, machine_id):
        m = self._machine(s, machine_id)
        return self._tag(self._live(s, machine_id) or self._new(s, m))

    def _line_machines(self, s, line_id):
        self.db.get(s, "line", line_id)
        return sorted(self.db.visible(s, "machine", line_id=line_id), key=lambda m: (m.name, str(m.id)))

    def list_for_line(self, s, line_id):
        out = [self._live(s, m.id) for m in self._line_machines(s, line_id)]
        return [self._tag(t) for t in out if t]

    def print_line(self, s, line_id, machine_ids=None):
        ms = self._line_machines(s, line_id)
        if machine_ids is not None:
            wanted = {str(x) for x in machine_ids}
            if not wanted <= {str(m.id) for m in ms}:
                raise StoreInvalidInput("every machine must be on this line", details={"field": "machine_ids"})
            ms = [m for m in ms if str(m.id) in wanted]
        out = []
        for m in ms:
            t = self._live(s, m.id) or self._new(s, m)
            t["printed_at"] = _now()
            out.append(self._tag(t))
        return out

    def _by_id(self, s, tag_id):
        for tenant, t in self.tags:
            if tenant == s.tenant_id and str(t["id"]) == str(tag_id):
                return t
        raise StoreNotFound(f"machine_tag {tag_id} not found")

    def revoke(self, s, tag_id):
        t = self._by_id(s, tag_id)
        if t["revoked"]:
            raise StoreInvalidTransition("this label is already revoked")
        t.update(revoked=True, revoked_at=_now())
        return self._tag(t)

    def reissue(self, s, machine_id):
        m = self._machine(s, machine_id)
        old = self._live(s, machine_id)
        if old:
            self.revoke(s, old["id"])
        return self._tag(self._new(s, m))

    def resolve(self, s, token):
        for tenant, t in self.tags:
            if tenant == s.tenant_id and t["token"] == token:
                if t["revoked"]:
                    raise StoreNotFound("this label was revoked; print a new one from the line's labels page",
                                        details={"reason": "revoked"})
                m = self._machine(s, t["machine_id"])
                ln = self.db.get(s, "line", m.line_id)
                p = self.db.get(s, "plant", ln.plant_id)
                return real.Resolved(tag_id=t["id"], machine_id=m.id, machine_name=m.name, line_id=ln.id,
                                     line_name=ln.name, plant_id=p.id, plant_name=p.name)
        raise StoreNotFound("label not found", details={"reason": "unknown"})

    # ---- card
    def card(self, s, machine_id):
        m = self._machine(s, machine_id)
        ln = self.db.get(s, "line", m.line_id)
        p = self.db.get(s, "plant", ln.plant_id)
        x = self.extras.get(str(machine_id), {})
        return real.Card(
            machine=real.MachineRef(id=m.id, name=m.name, line_id=ln.id, line_name=ln.name, plant_id=p.id,
                                    plant_name=p.name),
            open_faults=x.get("faults", []), fixes=x.get("fixes", []), spares=x.get("spares", []),
            sops=x.get("sops", []), recent_logs=self.list_logs(s, machine_id, limit=5))

    # ---- logs
    def _mine(self, s):
        return [(x, h) for tenant, x, h in self.logs if tenant == s.tenant_id]

    def get_log(self, s, log_id):
        for x, _ in self._mine(s):
            if str(x.id) == str(log_id):
                return x
        raise StoreNotFound(f"floor_log {log_id} not found")

    def list_logs(self, s, machine_id, *, limit=50):
        got = [x for x, _ in self._mine(s) if str(x.machine_id) == str(machine_id)]
        return sorted(got, key=lambda x: (x.logged_at, str(x.id)), reverse=True)[:limit]

    def record_logs(self, s, logs):
        if len(logs) > real.MAX_BATCH:
            raise StoreInvalidInput("too many logs", details={"field": "logs"})
        prepared, seen = [], set()
        for p in logs:
            d = real._cleaned(p)
            h = real._hash(d)
            if (p.client_id, h) not in seen:
                seen.add((p.client_id, h))
                prepared.append((p, d, h))
        for _, d, _ in prepared:
            self._machine(s, d["machine_id"])
        out = real.SyncResult(accepted=[], duplicates=[], conflicts=[])
        for p, d, h in prepared:
            same = [(x, hh) for x, hh in self._mine(s) if x.client_id == p.client_id]
            if any(hh == h for _, hh in same):
                out.duplicates.append(p.client_id)
                continue
            now = _now()
            row = real.Log(id=real.uuid7(), client_id=p.client_id, machine_id=UUID(str(d["machine_id"])),
                           conflict_of=same[0][0].id if same else None, tag_id=d["tag_id"], note=d["note"],
                           voice_text=d["voice_text"], photo_ref=d["photo_ref"],
                           photo_media_type=d["photo_media_type"], photo_caption=d["photo_caption"],
                           parts_used=d["parts_used"], minutes=d["minutes"], started_at=d["started_at"],
                           logged_at=d["logged_at"], stock_status="proposed" if d["parts_used"] else "none",
                           stock_note=None, stock_decided_by=None, stock_decided_at=None,
                           logged_by=UUID(str(s.user_id)), created_at=now)
            self.logs.append((s.tenant_id, row, h))
            (out.conflicts if same else out.accepted).append(row)
        return out

    def stock_proposals(self, s, *, status="proposed", cursor=None, limit=None):
        got = sorted((x for x, _ in self._mine(s) if x.stock_status == status), key=lambda x: str(x.id))
        return self.db.page(got, cursor, limit)

    def decide_stock(self, s, log_id, decision, *, note=None):
        if decision not in real.STOCK_DECISIONS:
            raise StoreInvalidInput("decision must be accepted or rejected", details={"field": "decision"})
        cur = self.get_log(s, log_id)
        if cur.stock_status != "proposed":
            raise StoreInvalidTransition("no proposed stock change on this log")
        new = real.Log(**{**cur.__dict__, "stock_status": decision, "stock_note": note,
                          "stock_decided_by": UUID(str(s.user_id)), "stock_decided_at": _now()})
        self.logs = [(t, new if x.id == cur.id else x, h) for t, x, h in self.logs]
        return new


def install_fake_machine_tags(monkeypatch, db) -> FakeMachineTags:
    fake = FakeMachineTags(db)
    monkeypatch.setattr(store, "machine_tags", fake, raising=False)
    return fake
