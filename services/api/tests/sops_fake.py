"""In-memory stand-in for store.sops (same transitions, checks and errors). Shared by route and e2e tests.
The real repository is covered against Postgres in packages/store/tests/test_sops_db.py."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

import store
from store import sops as real
from store.errors import StoreInvalidInput


def _now():
    return datetime.now(timezone.utc)


def _code(v):
    v = " ".join((v or "").split()).upper()
    return v[:100] or None


class FakeSops:
    SopIn = real.SopIn
    KINDS = real.KINDS
    STATUSES = real.STATUSES

    def __init__(self, db, incidents=None):
        self.db = db
        self.incidents = incidents
        self.rows: dict[UUID, tuple[str, real.Sop]] = {}
        self.revs: dict[UUID, list[real.Revision]] = {}
        self.people: dict[UUID, tuple[str, real.Person]] = {}
        self.skills: dict[UUID, tuple[str, real.Skill]] = {}
        self.levels: dict[tuple[UUID, UUID], tuple[str, real.PersonSkill]] = {}
        self.signoffs: list[tuple[str, real.Signoff]] = []

    # ---- helpers ----
    def _line(self, s, line_id):
        return self.db.get(s, "line", line_id)

    def _machine_on_line(self, s, machine_id, line_id):
        if machine_id is None:
            return None
        m = self.db.get(s, "machine", machine_id)
        if str(m.line_id) != str(line_id):
            raise StoreInvalidInput("the machine is not on this line")
        return m

    def _log(self, s, x, f, t, reason, version):
        self.revs.setdefault(x.id, []).append(real.Revision(
            uuid4(), version, f, t, reason, {"kind": x.kind, "title": x.title, "content": x.content}, UUID(s.user_id),
            _now()))

    def _put(self, s, x):
        self.rows[x.id] = (s.tenant_id, x)
        return x

    # ---- SOPs ----
    def create(self, s, p):
        if p.kind not in real.KINDS:
            raise StoreInvalidInput("kind must be sop or opl")
        if not (p.title or "").strip() or len(p.title.strip()) > 300:
            raise StoreInvalidInput("title must be 1 to 300 characters")
        line = self._line(s, p.line_id)
        m = self._machine_on_line(s, p.machine_id, p.line_id)
        now = _now()
        x = real.Sop(id=uuid4(), line_id=UUID(str(p.line_id)), line_name=line.name,
                     machine_id=UUID(str(p.machine_id)) if p.machine_id else None, machine_name=m.name if m else None,
                     fault_code=_code(p.fault_code), kind=p.kind, status="draft", title=p.title.strip(),
                     content=dict(p.content), source_incident_id=p.source_incident_id,
                     source_report_id=p.source_report_id, draft_meta=dict(p.draft_meta), version=1, approved_by=None,
                     approved_at=None, created_by=UUID(s.user_id), created_at=now, updated_at=now)
        self._put(s, x)
        self._log(s, x, None, "draft", None, 1)
        return x

    def get(self, s, sop_id):
        got = self.rows.get(UUID(str(sop_id)))
        if got is None or got[0] != s.tenant_id:
            raise store.StoreNotFound(f"SOP {sop_id} not found")
        return got[1]

    def update_content(self, s, sop_id, *, content, title=None, **kw):
        cur = self.get(s, sop_id)
        if cur.status != "draft":
            raise store.StoreInvalidTransition("an SOP in review or approved cannot be edited; reopen it as a draft")
        upd = {"content": dict(content), "title": (title or cur.title).strip(), "updated_at": _now()}
        if "machine_id" in kw:
            m = self._machine_on_line(s, kw["machine_id"], cur.line_id)
            upd.update(machine_id=kw["machine_id"], machine_name=m.name if m else None)
        if "fault_code" in kw:
            upd["fault_code"] = _code(kw["fault_code"])
        return self._put(s, replace(cur, **upd))

    def set_status(self, s, sop_id, to, *, reason=None):
        cur = self.get(s, sop_id)
        if to not in real.STATUSES:
            raise StoreInvalidInput("bad status")
        if to not in real.TRANSITIONS[cur.status]:
            raise store.StoreInvalidTransition(f"cannot move an SOP {cur.status} to {to}")
        version = cur.version
        if to == "approved":
            new = replace(cur, status="approved", approved_by=UUID(s.user_id), approved_at=_now())
        elif cur.status == "approved":
            version += 1
            new = replace(cur, status="draft", version=version, approved_by=None, approved_at=None)
        else:
            new = replace(cur, status=to)
        self._put(s, new)
        self._log(s, new, cur.status, to, reason, version)
        return new

    def history(self, s, sop_id):
        self.get(s, sop_id)
        return list(self.revs.get(UUID(str(sop_id)), []))

    def approved_version(self, s, sop_id, version):
        for r in self.history(s, sop_id):
            if r.to_status == "approved" and r.version == version:
                return r
        raise store.StoreNotFound(f"SOP {sop_id} has no approved version {version}")

    def _mine(self, s):
        return sorted((x for t, x in self.rows.values() if t == s.tenant_id), key=lambda x: x.created_at)

    def list_for_line(self, s, line_id, *, kind=None, status=None, machine_id=None, cursor=None, limit=None):
        self._line(s, line_id)
        got = [x for x in self._mine(s) if str(x.line_id) == str(line_id) and (kind is None or x.kind == kind)
               and (status is None or x.status == status) and (machine_id is None or x.machine_id == machine_id)]
        return self.db.page(got, cursor, limit)

    def list_for_source(self, s, *, incident_id=None, report_id=None):
        return [x for x in self._mine(s) if (incident_id and x.source_incident_id == incident_id)
                or (report_id and x.source_report_id == report_id)]

    def for_fault(self, s, *, machine_id, fault_code=None, limit=10):
        code = _code(fault_code)
        mine = [x for x in self._mine(s) if x.machine_id == machine_id and x.status == "approved"]
        same = [x for x in mine if code and x.fault_code == code]
        general = [x for x in mine if x.fault_code is None]
        return (same + general)[:limit]

    # ---- people and skills ----
    def add_person(self, s, line_id, name, *, shift="", role=None, user_id=None):
        self._line(s, line_id)
        if not (name or "").strip():
            raise StoreInvalidInput("name is required")
        p = real.Person(id=uuid4(), line_id=UUID(str(line_id)), name=name.strip(), shift=(shift or "").strip().lower(),
                        role=role, user_id=user_id, active=True, created_at=_now())
        self.people[p.id] = (s.tenant_id, p)
        return p

    def get_person(self, s, person_id):
        got = self.people.get(UUID(str(person_id)))
        if got is None or got[0] != s.tenant_id:
            raise store.StoreNotFound(f"person {person_id} not found")
        return got[1]

    def update_person(self, s, person_id, *, name=None, shift=None, role="__unset__", active=None):
        cur = self.get_person(s, person_id)
        new = replace(cur, name=name.strip() if name else cur.name,
                      shift=shift.strip().lower() if shift is not None else cur.shift,
                      role=cur.role if role == "__unset__" else role, active=cur.active if active is None else active)
        self.people[new.id] = (s.tenant_id, new)
        return new

    def list_people(self, s, line_id, *, include_inactive=False):
        self._line(s, line_id)
        got = [p for t, p in self.people.values() if t == s.tenant_id and str(p.line_id) == str(line_id)
               and (p.active or include_inactive)]
        return sorted(got, key=lambda p: (p.shift, p.name))

    def sync_skills(self, s, line_id, defs):
        self._line(s, line_id)
        have = {k.key: (kid, k) for kid, (t, k) in self.skills.items() if t == s.tenant_id
                and str(k.line_id) == str(line_id)}
        for d in defs:
            if d["key"] in have:
                kid, k = have[d["key"]]
                self.skills[kid] = (s.tenant_id, replace(k, name=d["name"]))
                continue
            mid = UUID(str(d["machine_id"])) if d.get("machine_id") else None
            k = real.Skill(id=uuid4(), line_id=UUID(str(line_id)), key=d["key"], name=d["name"], kind=d["kind"],
                           machine_id=mid, fault_code=_code(d.get("fault_code")))
            self.skills[k.id] = (s.tenant_id, k)
        return self.list_skills(s, line_id)

    def list_skills(self, s, line_id):
        return [k for t, k in self.skills.values() if t == s.tenant_id and str(k.line_id) == str(line_id)]

    def confirm_level(self, s, person_id, skill_id, level, *, evidence=(), note=None):
        if not isinstance(level, int) or not 0 <= level <= 4:
            raise StoreInvalidInput("level must be 0 to 4")
        p = self.get_person(s, person_id)
        t, k = self.skills[skill_id]
        if t != s.tenant_id or k.line_id != p.line_id:
            raise StoreInvalidInput("the skill and the person are on different lines")
        lv = real.PersonSkill(person_id=p.id, skill_id=k.id, skill_key=k.key, level=level, evidence=list(evidence),
                              note=note, confirmed_by=UUID(s.user_id), confirmed_at=_now())
        self.levels[(p.id, k.id)] = (s.tenant_id, lv)
        return lv

    def list_levels(self, s, line_id):
        keys = {k.id for k in self.list_skills(s, line_id)}
        return [lv for (pid, kid), (t, lv) in self.levels.items() if t == s.tenant_id and kid in keys]

    # ---- sign-offs ----
    def sign_off(self, s, sop_id, person_id, *, trainer_person_id=None, note=None):
        x = self.get(s, sop_id)
        if x.status != "approved":
            raise store.StoreInvalidTransition("only an approved SOP can be signed off")
        p = self.get_person(s, person_id)
        tp = self.get_person(s, trainer_person_id) if trainer_person_id else None
        for who in (p, tp):
            if who is not None and who.line_id != x.line_id:
                raise StoreInvalidInput("the person is not on this SOP's line")
        if tp is not None and tp.id == p.id:
            raise StoreInvalidInput("a person cannot sign themselves off")
        if any(t == s.tenant_id and o.sop_id == x.id and o.sop_version == x.version and o.person_id == p.id
               for t, o in self.signoffs):
            raise StoreInvalidInput(f"already signed off on version {x.version}")
        o = real.Signoff(id=uuid4(), sop_id=x.id, sop_version=x.version, sop_title=x.title, sop_kind=x.kind,
                         machine_id=x.machine_id, fault_code=x.fault_code, person_id=p.id, person_name=p.name,
                         trainer_person_id=tp.id if tp else None, trainer_name=tp.name if tp else None, note=note,
                         signed_by=UUID(s.user_id), signed_at=_now())
        self.signoffs.append((s.tenant_id, o))
        return o

    def list_signoffs(self, s, sop_id):
        self.get(s, sop_id)
        return [o for t, o in self.signoffs if t == s.tenant_id and o.sop_id == UUID(str(sop_id))]

    def signoffs_for_line(self, s, line_id):
        mine = {x.id for x in self._mine(s) if str(x.line_id) == str(line_id)}
        return [o for t, o in self.signoffs if t == s.tenant_id and o.sop_id in mine]

    # ---- evidence ----
    def incident_work(self, s, line_id):
        if self.incidents is None:
            return []
        out = {}
        for inc in self.incidents.incidents.values():
            if str(inc.tenant_id) != str(s.tenant_id) or str(inc.line_id) != str(line_id) \
                    or inc.status not in ("resolved", "closed"):
                continue
            who = []
            if inc.owner_id:
                who.append((inc.owner_id, "fixed"))
            for e in self.incidents.events.get(inc.id, []):
                if e.author_id and e.kind != "status_change":
                    who.append((e.author_id, "fixed" if e.kind in ("action", "check") and e.result == "worked"
                                else "assisted"))
            for uid, role in who:
                key = (inc.id, uid)
                if key not in out or role == "fixed":
                    out[key] = real.IncidentWork(incident_id=inc.id, machine_id=inc.machine_id,
                                                 fault_code=inc.fault_code, title=inc.title,
                                                 resolved_at=inc.resolved_at, user_id=uid, role=role)
        return list(out.values())


class FakeFaultCodes:
    """store.fault_codes.list_for_machine only."""

    def __init__(self):
        self.by_machine: dict[str, list] = {}

    def add(self, machine_id, code, meaning=""):
        from types import SimpleNamespace

        self.by_machine.setdefault(str(machine_id), []).append(SimpleNamespace(code=code, meaning=meaning))

    def list_for_machine(self, s, machine_id, limit=500):
        return list(self.by_machine.get(str(machine_id), []))[:limit]
