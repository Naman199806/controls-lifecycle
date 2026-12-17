"""Alerts people trust (brief 240): health, mutes with an audit, line settings, resolve, escalation to the manager.

Validation and mapping run without a database; the flow runs on a real Postgres (all migrations, RLS) and skips without
STORE_TEST_DATABASE_URL."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from sqlalchemy import text

from api.routes import alerts_quality as routes
from api.routes import alerts_rules

REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read", "plant:write"})
READ = frozenset({"plant:read"})


# ---- without a database ----------------------------------------------------------------------------

def test_validation():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    lid = str(uuid.uuid4())
    for bad in ({"line_id": lid, "reason": "x", "hours": 2}, {"line_id": lid, "reason": "Sensor swap", "hours": 0},
                {"line_id": lid, "reason": "Sensor swap", "hours": 24 * 31}, {"line_id": lid, "reason": "Sensor swap", "hours": 2, "kind": "coffee"},
                {"reason": "Sensor swap", "hours": 2}):
        assert c.post("/alerts/mutes", json=bad).status_code == 422, bad
    for bad in ({"dedupe_window_minutes": 0}, {"chatter_limit_per_hour": 0}, {"thresholds": {"coffee": 3}},
                {"quiet_windows": [{"shift": "Night", "start": "25:00", "end": "06:00"}]}, {"manager_escalate_minutes": 0}):
        assert c.put(f"/alerts/line-settings/{lid}", json=bad).status_code == 422, bad
    assert c.get("/alerts/health", params={"hours": 0}).status_code == 422


def event(**kw):
    base = dict(id=uuid.uuid4(), line_id=uuid.uuid4(), line_name="Filler", recipient_id=uuid.uuid4(), kind="line_down",
                event_key="k", title="Filler was down 40 min", detail="jam", deep_link="/incidents/1", channel="push",
                rule="ALERT-THRESHOLD-1", source="s", reason_note="", escalated_from=None, created_at=NOW, acknowledged_at=None,
                state="open", occurrence_count=1, last_fired_at=NOW, machine_id=None, trip_value=None, threshold_value=None,
                chattering=False, resolved_at=None, escalated_to_manager_at=None)
    base.update(kw)
    return N(**base)


def test_every_alert_says_why():
    out = alerts_rules.event_out(event(trip_value=40.0, threshold_value=30.0, occurrence_count=3, chattering=True))
    assert "40 minutes" in out.why and "30 minutes" in out.why and out.why_rule_id == "ALERT-THRESHOLD-1"
    assert out.tune_link.startswith("/alerts/settings?kind=line_down") and out.deep_link == "/incidents/1"
    assert out.occurrence_count == 3 and out.chattering and out.state == "open"
    old = alerts_rules.event_out(event())                                   # stored before brief 240: no number, still a reason
    assert "Line down" in old.why and old.why_rule_id == "ALERT-THRESHOLD-1"
    assert alerts_rules.event_out(event(escalated_to_manager_at=NOW)).escalated_to_manager is True


def test_build_health_names_people_and_lines_and_marks_muted():
    line, owner = uuid.uuid4(), uuid.uuid4()
    rows = [N(id=uuid.uuid4(), recipient_id=owner, recipient_name="Olga", kind="line_down", line_id=line, line_name="Filler",
              count=7, state="open", created_at=NOW - timedelta(hours=30), last_fired_at=NOW - timedelta(minutes=5))]
    fires = [N(line_id=line, kind="line_down", machine_id=None, fired_at=NOW - timedelta(minutes=m), fact_key=f"k{m}", muted=False)
             for m in range(1, 8)]
    muted = N(id=uuid.uuid4(), line_id=line, line_name="Filler", kind="review_waiting", muted_by=owner, reason="Planned outage",
              muted_at=NOW, muted_until=NOW + timedelta(hours=3))
    h = routes.build_health(rows, fires, [muted], {line: "Filler"}, NOW, 24, 5)
    assert h.people[0].name == "Olga" and h.people[0].alerts == 7
    assert h.noisiest[0].line_name == "Filler" and h.noisiest[0].count == 7 and h.noisiest[0].tune_link.startswith("/alerts/settings?")
    assert h.chattering[0].fires_last_hour == 7
    assert h.standing[0].open_hours == 30.0 and h.standing[0].recipient == "Olga"
    assert h.muted[0].label == "Review waiting" and "Planned outage" in h.muted[0].text
    assert h.source.startswith("Alert quality rules")


# ---- on a real database ----------------------------------------------------------------------------

def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.alert_fire')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            elif raw.execute("select to_regclass('public.alert_event')").fetchone()[0] is None:
                files = [REPO / "db" / "migrations" / "0058_alerts.sql", REPO / "db" / "migrations" / "0240_alert_quality.sql"]
            else:
                files = [REPO / "db" / "migrations" / "0240_alert_quality.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    out: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        ta = conn.execute(text("insert into tenant (name) values ('Quality Tenant A') returning id")).scalar_one()
        tb = conn.execute(text("insert into tenant (name) values ('Quality Tenant B') returning id")).scalar_one()
        for name, t, role in (("owner", ta, "owner"), ("manager", ta, "member"), ("other", tb, "owner")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t, "u": uid, "r": role})
            out[name] = (str(t), str(uid))
    return out


@pytest.fixture
def client(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)

    def as_(name: str, scopes=SCOPES):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=scopes)
        return c
    return as_


@pytest.fixture
def inbox(engine, people, monkeypatch):
    """The brief 129 inbox routes (GET/ack), as one person."""
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(alerts_rules.router)

    def as_(name: str):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=SCOPES)
        return c
    return as_


def a_line(engine, people) -> str:
    from store import line_hub as hub
    from store import lines, plants, tenant_session
    t, o = people["owner"]
    with tenant_session(engine, t, o) as s:
        p = plants.create(s, f"Quality plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Filler line")
        hub.set_stewards(s, ln.id, [hub.StewardIn(user_id=uuid.UUID(o), role="owner", display_name="Olga")])
    return str(ln.id)


def send(engine, people, line, key=None, **kw):
    from store import alerts as repo
    from store import service_session
    t, o = people["owner"]
    base = dict(recipient_id=uuid.UUID(o), line_id=uuid.UUID(line), kind="line_down", event_key=key or f"downtime:{uuid.uuid4()}", title="Filler was down 40 min",
                detail="jam", deep_link="/incidents/1", channel="push", rule="ALERT-THRESHOLD-1", source="s",
                trip_value=40.0, threshold_value=30.0)
    base.update(kw)
    with service_session(engine) as sv:
        [e] = repo.record_sends(sv, uuid.UUID(t), [repo.SendIn(**base)], datetime.now(timezone.utc))
    return e


def test_mute_needs_a_reason_is_listed_as_muted_and_audited(engine, client, people):
    line = a_line(engine, people)
    c = client("owner")
    assert c.post("/alerts/mutes", json={"line_id": line, "kind": "line_down", "reason": "  ", "hours": 2}).status_code == 422
    r = c.post("/alerts/mutes", json={"line_id": line, "kind": "line_down", "reason": "Sensor swap in progress", "hours": 2})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["label"] == "Line down" and "Sensor swap in progress" in m["text"]
    shown = c.get("/alerts/mutes", params={"line_id": line}).json()
    assert [x["id"] for x in shown] == [m["id"]]                              # a muted rule shows as muted, never gone
    assert c.get("/alerts/health", params={"line_id": line}).json()["muted"][0]["id"] == m["id"]
    assert client("other").get("/alerts/mutes", params={"line_id": line}).json() == []          # another company sees nothing
    assert client("other").post("/alerts/mutes", json={"line_id": line, "reason": "nope nope", "hours": 1}).status_code == 404
    c = client("owner")                                                      # one client, one identity at a time
    again = c.post("/alerts/mutes", json={"line_id": line, "kind": "line_down", "reason": "Extended", "hours": 4}).json()
    assert [x["id"] for x in c.get("/alerts/mutes", params={"line_id": line}).json()] == [again["id"]]   # replaced, not stacked
    assert c.post(f"/alerts/mutes/{again['id']}/end").status_code == 200
    assert c.get("/alerts/mutes", params={"line_id": line}).json() == []
    audit = c.get("/alerts/mutes/audit", params={"line_id": line}).json()
    assert [(a["action"], a["reason"]) for a in audit] == [("unmute", "Extended"), ("mute", "Extended"), ("mute", "Sensor swap in progress")]
    assert all(a["actor"] == people["owner"][1] for a in audit)


def test_line_settings_roundtrip(engine, client, people):
    line = a_line(engine, people)
    c = client("owner")
    d = c.get(f"/alerts/line-settings/{line}").json()
    assert d["saved"] is False and d["dedupe_window_minutes"] == 30 and d["chatter_limit_per_hour"] == 5
    body = {"dedupe_window_minutes": 45, "chatter_limit_per_hour": 8, "manager_escalate_minutes": 90, "utc_offset_minutes": -300,
            "thresholds": {"line_down": 20}, "quiet_windows": [{"shift": "Night", "start": "22:00", "end": "06:00"}]}
    got = c.put(f"/alerts/line-settings/{line}", json=body)
    assert got.status_code == 200, got.text
    again = c.get(f"/alerts/line-settings/{line}").json()
    assert again["saved"] and again["thresholds"] == {"line_down": 20.0} and again["quiet_windows"][0]["shift"] == "Night"
    assert client("other").get(f"/alerts/line-settings/{line}").status_code == 404


def test_state_goes_open_acknowledged_resolved_and_never_back(engine, client, inbox, people):
    line = a_line(engine, people)
    e = send(engine, people, line)
    assert e.state == "open" and inbox("owner").get(f"/me/alerts/{e.id}").json()["state"] == "open"
    assert inbox("owner").post(f"/me/alerts/{e.id}/ack").json()["state"] == "acknowledged"
    assert inbox("owner").post(f"/me/alerts/{e.id}/ack").json()["state"] == "acknowledged"      # idempotent
    assert client("manager").post(f"/me/alerts/{e.id}/resolve").status_code == 404              # only the recipient
    done = client("owner").post(f"/me/alerts/{e.id}/resolve")
    assert done.status_code == 200 and done.json()["state"] == "resolved"
    assert inbox("owner").post(f"/me/alerts/{e.id}/ack").status_code == 422                      # not back to acknowledged


def test_fires_group_into_one_alert_with_a_count_and_health_sees_them(engine, client, inbox, people):
    from store import alerts as repo
    from store import service_session
    line = a_line(engine, people)
    e = send(engine, people, line)
    t, o = people["owner"]
    fires = [repo.FireIn(line_id=uuid.UUID(line), kind="line_down", fact_key=f"downtime:{line}:{i}", fired_at=e.created_at - timedelta(minutes=i),
                         bump_recipients=(uuid.UUID(o),)) for i in range(1, 8)]
    with service_session(engine) as sv:
        assert repo.record_fires(sv, t, fires, e.created_at) == 7
        assert repo.record_fires(sv, t, fires, e.created_at) == 0                    # a re-run adds nothing: the count is not inflated
        times = repo.fire_times(sv, t, uuid.UUID(line), "line_down", e.created_at - timedelta(hours=1))
        repo.set_chattering(sv, t, uuid.UUID(line), "line_down", len(times) > 5)
    c = client("owner")
    got = inbox("owner").get(f"/me/alerts/{e.id}").json()
    assert got["occurrence_count"] == 8 and got["chattering"] is True
    h = c.get("/alerts/health", params={"line_id": line, "hours": 24})
    assert h.status_code == 200, h.text
    body = h.json()
    assert body["people"][0]["alerts"] == 8 and body["noisiest"][0]["count"] == 8 and body["noisiest"][0]["tune_link"].startswith("/alerts/settings?")


def test_manager_escalation_happens_once_and_only_if_still_open(engine, people):
    from store import alerts as repo
    from store import service_session
    line = a_line(engine, people)
    t, o = people["owner"]
    m = people["manager"][1]
    with engine.begin() as conn:
        for uid, name in ((o, "Olga"), (m, "Marta")):
            conn.execute(text("insert into org_person (tenant_id, id, name, joined) values (:t, :u, :n, true) on conflict do nothing"),
                         {"t": t, "u": uid, "n": name})
        boss = uuid.uuid4()
        conn.execute(text("insert into org_position (id, tenant_id, person_id, title, level) values (:i, :t, :u, 'Plant manager', 'manager')"),
                     {"i": boss, "t": t, "u": m})
        conn.execute(text("insert into org_position (id, tenant_id, person_id, title, level, reports_to_position_id) "
                          "values (:i, :t, :u, 'Line owner', 'lead', :b)"), {"i": uuid.uuid4(), "t": t, "u": o, "b": boss})
    e = send(engine, people, line, key=f"downtime:{uuid.uuid4()}")
    later = e.created_at + timedelta(hours=2)
    with service_session(engine) as sv:
        assert str(repo.manager_of(sv, t, uuid.UUID(o))) == m
        assert repo.manager_of(sv, t, uuid.UUID(m)) is None
        [ev] = [x for x in repo.open_events_for_escalation(sv, t, later) if x.id == e.id]
        first = repo.escalate_to_manager(sv, ev, uuid.UUID(m), later)
        second = repo.escalate_to_manager(sv, ev, uuid.UUID(m), later + timedelta(minutes=1))
    assert first is not None and first.recipient_id == uuid.UUID(m) and first.rule == "ALERT-ESCALATE-2"
    assert first.escalated_from == e.event_key and second is None
    with service_session(engine) as sv:
        assert e.id not in [x.id for x in repo.open_events_for_escalation(sv, t, later + timedelta(hours=1))]
    acked = send(engine, people, line, key=f"downtime:{uuid.uuid4()}")
    from store import tenant_session
    with tenant_session(engine, t, o) as s:
        repo.acknowledge_event(s, acked.id)
    with service_session(engine) as sv:
        assert acked.id not in [x.id for x in repo.open_events_for_escalation(sv, t, later)]     # acknowledged: never escalates
