"""Coverage for api.routes.alerts_quality over an in-memory store.alerts stand-in (tenant-keyed). The SQL and RLS are
covered by tests/test_alerts_quality_routes.py on Postgres."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
import store._sql as sql
from store import alerts

from api.routes import alerts_quality as routes
from cov267_api import install_session, make_client
from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, principal

NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
LINE_A, LINE_B = uuid4(), uuid4()
OWNER = {LINE_A: TENANT_A, LINE_B: TENANT_B}


class Fake:
    def __init__(self):
        self.mutes = []
        self.audit = []
        self.settings = {}
        self.events = {}
        self.rows = []
        self.fires = []

    def visible(self, s, table, id_):
        if OWNER.get(id_) != s.tenant_id:
            raise store.StoreNotFound(f"{table} not found")

    def health_rows(self, s, since, *, line_id=None, plant_id=None):
        return [r for r in self.rows if OWNER[r.line_id] == s.tenant_id]

    def health_fires(self, s, since, *, line_id=None, plant_id=None):
        return [f for f in self.fires if OWNER[f.line_id] == s.tenant_id]

    def list_mutes(self, s, now, *, line_id=None):
        return [m for m in self.mutes if OWNER[m.line_id] == s.tenant_id and (line_id is None or m.line_id == line_id)]

    def get_line_setting(self, s, line_id):
        return self.settings.get((s.tenant_id, line_id)) or N(
            line_id=line_id, saved=False, dedupe_window_minutes=30, chatter_limit_per_hour=6, manager_escalate_minutes=60,
            utc_offset_minutes=0, thresholds={}, quiet_windows=[])

    def line_names(self, s, ids):
        return {i: "Filler" for i in ids}

    def mute_audit(self, s, line_id, limit):
        return [a for a in self.audit if a.line_id == line_id][:limit]

    def set_mute(self, s, line_id, kind, reason, until, now):
        m = N(id=uuid4(), line_id=line_id, line_name="Filler", kind=kind, reason=reason, muted_by=USER_A, muted_at=now,
              muted_until=until)
        self.mutes.append(m)
        self.audit.append(N(id=uuid4(), line_id=line_id, kind=kind, action="mute", actor=USER_A, reason=reason,
                            muted_until=until, at=now))
        return m

    def end_mute(self, s, mute_id, now):
        for m in self.mutes:
            if m.id == mute_id and OWNER[m.line_id] == s.tenant_id:
                self.mutes.remove(m)
                return m
        raise store.StoreNotFound("mute not found")

    def save_line_setting(self, s, line_id, **kw):
        row = N(line_id=line_id, saved=True, **kw)
        self.settings[(s.tenant_id, line_id)] = row
        return row

    def resolve_event(self, s, alert_id):
        e = self.events.get((s.tenant_id, alert_id))
        if e is None:
            raise store.StoreNotFound("alert not found")
        return e


def alert_event(**kw):
    base = dict(id=uuid4(), line_id=LINE_A, line_name="Filler", kind="line_down", title="Down", detail="jam",
                deep_link="/x", escalated_from=None, reason_note="", rule="R1", source="s", created_at=NOW,
                acknowledged_at=None, state="resolved")
    base.update(kw)
    return N(**base)


@pytest.fixture
def env(monkeypatch):
    fake = Fake()
    for n in ("health_rows", "health_fires", "list_mutes", "get_line_setting", "line_names", "mute_audit", "set_mute",
              "end_mute", "save_line_setting", "resolve_event"):
        monkeypatch.setattr(alerts, n, getattr(fake, n))
    monkeypatch.setattr(sql, "require_visible", fake.visible)
    install_session(monkeypatch)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    c, who = make_client(routes.router)
    return c, who, fake


def test_default_clock():
    assert datetime.now(timezone.utc) - routes.__dict__["_now"]() < timedelta(seconds=5)


def test_health_builds_people_noisiest_chattering_standing(env):
    c, _, fake = env
    p1, p2 = uuid4(), uuid4()
    fake.rows = [N(id=uuid4(), recipient_id=p1, recipient_name="Ana", kind="line_down", line_id=LINE_A, count=1,
                   state="open", created_at=NOW - timedelta(hours=30 if i == 0 else 1), last_fired_at=NOW) for i in range(40)]
    fake.rows += [N(id=uuid4(), recipient_id=p2, recipient_name=None, kind="review_waiting", line_id=LINE_A, count=2,
                    state="resolved", created_at=NOW - timedelta(hours=2), last_fired_at=NOW)]
    fake.fires = [N(kind="line_down", line_id=LINE_A, machine_id=uuid4() if i % 2 else None, fired_at=NOW - timedelta(minutes=i),
                    fact_key="k") for i in range(12)]
    fake.set_mute(N(tenant_id=TENANT_A), LINE_A, None, "Sensor swap", NOW + timedelta(hours=2), NOW)
    r = c.get("/alerts/health", params={"hours": 24})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["window_hours"] == 24 and b["people"] and b["noisiest"]
    assert b["chattering"] and b["chattering"][0]["line_name"] == "Filler"
    assert b["muted"][0]["label"] == "All rules" and b["muted"][0]["text"].startswith("Muted until")
    assert any(p["name"] == "Ana" for p in b["people"])
    assert all(p["name"] for p in b["people"])


def test_health_with_line_and_plant_filters(env):
    c, _, fake = env
    plant = uuid4()
    OWNER[plant] = TENANT_A
    r = c.get("/alerts/health", params={"line_id": str(LINE_A), "plant_id": str(plant)})
    assert r.status_code == 200 and r.json()["people"] == []
    del OWNER[plant]


def test_health_other_tenant_line_and_plant_404(env):
    c, _, _ = env
    assert c.get("/alerts/health", params={"line_id": str(LINE_B)}).status_code == 404
    assert c.get("/alerts/health", params={"plant_id": str(uuid4())}).status_code == 404
    assert c.get("/alerts/health", params={"hours": 24 * 31}).status_code == 422


def test_health_never_leaks_other_tenant_rows(env):
    c, who, fake = env
    fake.rows = [N(id=uuid4(), recipient_id=uuid4(), recipient_name="B-person", kind="line_down", line_id=LINE_B, count=1,
                   state="open", created_at=NOW, last_fired_at=NOW)]
    assert c.get("/alerts/health").json()["people"] == []
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert [p["name"] for p in c.get("/alerts/health").json()["people"]] == ["B-person"]


def test_mute_lifecycle_and_audit(env):
    c, _, _ = env
    r = c.post("/alerts/mutes", json={"line_id": str(LINE_A), "kind": "line_down", "reason": "Sensor swap", "hours": 2})
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    assert r.json()["label"] == "Line down"
    assert [m["id"] for m in c.get("/alerts/mutes").json()] == [mid]
    assert [m["id"] for m in c.get("/alerts/mutes", params={"line_id": str(LINE_A)}).json()] == [mid]
    assert c.get("/alerts/mutes/audit", params={"line_id": str(LINE_A)}).json()[0]["action"] == "mute"
    assert c.post(f"/alerts/mutes/{mid}/end").status_code == 200
    assert c.get("/alerts/mutes").json() == []
    assert c.post(f"/alerts/mutes/{mid}/end").status_code == 404


def test_mute_errors(env):
    c, who, _ = env
    body = {"line_id": str(LINE_A), "reason": "Sensor swap", "hours": 2}
    assert c.post("/alerts/mutes", json={**body, "reason": "   "}).status_code == 422       # blank after strip
    assert c.post("/alerts/mutes", json={**body, "line_id": str(LINE_B)}).status_code == 404  # another tenant's line
    assert c.get("/alerts/mutes/audit", params={"line_id": str(LINE_B)}).status_code == 404
    assert c.get("/alerts/mutes/audit").status_code == 422
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.post("/alerts/mutes", json=body).status_code == 403
    assert c.post(f"/alerts/mutes/{uuid4()}/end").status_code == 403
    assert c.put(f"/alerts/line-settings/{LINE_A}", json={}).status_code == 403
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get("/alerts/mutes").status_code == 403


def test_mutes_are_per_tenant(env):
    c, who, _ = env
    mid = c.post("/alerts/mutes", json={"line_id": str(LINE_A), "reason": "Sensor swap", "hours": 2}).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get("/alerts/mutes").json() == []
    assert c.post(f"/alerts/mutes/{mid}/end").status_code == 404


def test_line_settings_default_save_and_validation(env):
    c, who, _ = env
    d = c.get(f"/alerts/line-settings/{LINE_A}").json()
    assert d["saved"] is False and d["chatter_limit_per_hour"] == 6
    body = {"dedupe_window_minutes": 15, "chatter_limit_per_hour": 4, "manager_escalate_minutes": 90, "utc_offset_minutes": -300,
            "thresholds": {"line_down": 20}, "quiet_windows": [{"shift": "Night", "start": "22:00", "end": "06:00"}]}
    r = c.put(f"/alerts/line-settings/{LINE_A}", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["saved"] is True and r.json()["quiet_windows"][0]["shift"] == "Night"
    assert c.put(f"/alerts/line-settings/{LINE_A}", json={**body, "thresholds": {"line_down": -5}}).status_code == 422
    assert c.get(f"/alerts/line-settings/{LINE_B}").status_code == 404
    assert c.put(f"/alerts/line-settings/{LINE_B}", json=body).status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/alerts/line-settings/{LINE_A}").status_code == 404


def test_resolve_alert(env):
    c, who, fake = env
    ev = alert_event()
    fake.events[(TENANT_A, ev.id)] = ev
    r = c.post(f"/me/alerts/{ev.id}/resolve")
    assert r.status_code == 200 and r.json()["state"] == "resolved"
    assert c.post(f"/me/alerts/{uuid4()}/resolve").status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.post(f"/me/alerts/{ev.id}/resolve").status_code == 404
