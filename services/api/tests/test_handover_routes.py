"""Handover routes (brief 289). Mapping runs without a database; the flow runs on a real Postgres (all migrations,
RLS) and skips without STORE_TEST_DATABASE_URL. The router is mounted on a local app (api.main registers it too)."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from sqlalchemy import text

from api.routes import handover as routes

REPO = Path(__file__).resolve().parents[3]
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
NOW = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)


def test_out_maps_items_and_who_may_acknowledge():
    me, other = uuid.uuid4(), uuid.uuid4()
    item = N(kind="loss", rank=1, text="Jam: 5 min in 1 stop", minutes=5.0, safety=False, source_kind="stop",
             source_id="s1", href="/lines/x/live")
    base = dict(id=uuid.uuid4(), line_id=uuid.uuid4(), shift_name="B", start_at=NOW, end_at=NOW, status="signed",
                summary="s", numbers={}, items=[item], lead_note=None, voice_note=None, signed_by=other,
                signed_name="Ana", signed_at=NOW, acknowledged_name=None, acknowledged_at=None)
    o = routes._out(N(**base), N(user_id=me))
    assert o.can_acknowledge and not o.can_edit and not o.can_sign and o.items[0].href == "/lines/x/live"
    assert "No AI" in o.rule and o.href == f"/lines/{base['line_id']}/handover?id={base['id']}"
    assert not routes._out(N(**{**base, "signed_by": me}), N(user_id=me)).can_acknowledge
    d = routes._out(N(**{**base, "status": "draft", "signed_by": None}), N(user_id=me))
    assert d.can_edit and d.can_sign and not d.can_acknowledge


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
        if raw.execute("select to_regclass('public.handover_carry')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [f for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")) if f.name >= "0363"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    out: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        ta = conn.execute(text("insert into tenant (name) values ('Handover A') returning id")).scalar_one()
        tb = conn.execute(text("insert into tenant (name) values ('Handover B') returning id")).scalar_one()
        for name, t in (("outgoing", ta), ("incoming", ta), ("other", tb)):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": t, "u": uid})
            out[name] = (str(t), str(uid))
    return out


@pytest.fixture
def client(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    from api.routes import carry

    c, who = make_client(routes.router, carry.router)

    def as_(name: str, scopes=WRITE):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=scopes)
        return c
    return as_


def _seed(engine, tenant, user):
    from store import incidents as inc, lines, machines, plants, tenant_session
    end = datetime.now(timezone.utc).replace(microsecond=0)
    with tenant_session(engine, tenant, user) as s:
        ln = lines.create(s, plants.create(s, f"HO plant {uuid.uuid4().hex[:6]}").id, "Line 1")
        m = machines.create(s, ln.id, "Filler")
        s.conn.execute(text("""insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at,
                               reason_text) values (:t, :l, :m, :k, :a, :b, 'Jam')"""),
                       {"t": s.tenant_id, "l": ln.id, "m": m.id, "k": uuid.uuid4().hex,
                        "a": end - timedelta(hours=5), "b": end - timedelta(hours=4)})
        inc.create(s, inc.IncidentIn(title="Capper fault", machine_id=m.id, started_at=end - timedelta(hours=1)))
    return str(ln.id), end


def test_draft_sign_acknowledge_history_and_isolation(engine, client, people):
    as_ = client
    line, end = _seed(engine, *people["outgoing"])
    body = {"shift_name": "B", "start_at": (end - timedelta(hours=8)).isoformat(), "end_at": end.isoformat()}

    r = as_("outgoing").post(f"/lines/{line}/handovers", json=body)
    assert r.status_code == 200, r.text
    d = r.json()
    assert [i["kind"] for i in d["items"]] == ["down", "loss"] and d["status"] == "draft" and d["can_sign"]
    assert all(i["href"].startswith("/") and i["source_id"] for i in d["items"])

    hid = d["id"]
    p = as_("outgoing").patch(f"/handovers/{hid}", json={"lead_note": "Capper needs a look", "voice_note": "Belt slipping"})
    assert p.status_code == 200 and p.json()["voice_note"] == "Belt slipping"
    assert as_("outgoing").post(f"/handovers/{hid}/sign", json={"name": "Ana"}).status_code == 422      # safety first
    assert as_("outgoing").put(f"/handover-carry/handover/{hid}", json={"safety": {"none": True}}).status_code == 200
    assert as_("outgoing").post(f"/handovers/{hid}/sign", json={"name": "Ana"}).json()["status"] == "signed"
    assert as_("outgoing").patch(f"/handovers/{hid}", json={"lead_note": "x"}).status_code == 409
    assert as_("outgoing").post(f"/handovers/{hid}/acknowledge", json={"name": "Ana"}).status_code == 409  # the signer

    w = as_("incoming", READ).get(f"/lines/{line}/handovers/waiting").json()
    assert [(x["id"], x["overdue"]) for x in w] == [(hid, False)]
    a = as_("incoming").post(f"/handovers/{hid}/acknowledge", json={"name": "Ben"})
    assert a.status_code == 200 and a.json()["status"] == "acknowledged"
    assert as_("incoming", READ).get(f"/lines/{line}/handovers/waiting").json() == []

    hist = as_("incoming", READ).get(f"/lines/{line}/handovers", params={"q": "capper"}).json()
    assert [x["id"] for x in hist["items"]] == [hid]
    assert as_("incoming", READ).get(f"/lines/{line}/handovers", params={"q": "zzzz"}).json()["items"] == []
    t = as_("incoming", READ).get(f"/handovers/{hid}/text")
    assert t.status_code == 200 and "Capper needs a look" in t.json()["text"] and "/incidents/" in t.json()["text"]

    assert as_("other", READ).get(f"/handovers/{hid}").status_code == 404
    assert as_("other", READ).get(f"/lines/{line}/handovers").status_code == 404
    bad = {**body, "end_at": body["start_at"]}
    assert as_("outgoing").post(f"/lines/{line}/handovers", json=bad).status_code == 422
