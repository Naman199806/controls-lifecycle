"""HMI routes (brief 91). The token checks run without a database (view backend stand-in); the rest runs
on a real Postgres with RLS (STORE_TEST_DATABASE_URL, skipped otherwise)."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import hmi

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "packages" / "parser" / "tests" / "hmi" / "fixtures"
M1 = uuid.UUID("0190d0a8-6a1e-7c2b-9a3e-000000000001")
T0 = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)


# ---- token handling, no database ---------------------------------------------------------------------

def fake_view(machine_id, *, incident=True):
    return SimpleNamespace(
        machine_id=machine_id, machine_name="Filler 3", line_name="Line 1", state="faulted", state_since=T0,
        last_seen=T0, fault_code="101", alarm_text="Infeed jam",
        faults=(SimpleNamespace(code="101", meaning="Infeed jam", causes=("Bottle down",), remedy="Clear infeed",
                                manual="Filler manual.pdf", page=42, quote="q"),),
        spares=(SimpleNamespace(catalog_number="42EF-D2MPAK-F4", on_shelf=3, locations=("Storeroom A (bin 12): 3",),
                                lifecycle=None),),
        seen_before=SimpleNamespace(count=2, last_at=T0 - timedelta(days=2), last_minutes=12.0, fixes=()),
        open_incident=SimpleNamespace(id=uuid.uuid4(), title="101: Infeed jam", status="open", started_at=T0)
        if incident else None, notes=())


class Backend:
    def __init__(self):
        self.grants = {"hmi_good": SimpleNamespace(token_id=uuid.uuid4(), tenant_id=uuid.uuid4(), machine_id=M1,
                                                   user_id=uuid.uuid4())}

    def resolve(self, token):
        return self.grants.get(token)

    def view(self, grant):
        return fake_view(grant.machine_id)


@pytest.fixture
def view_client(monkeypatch):
    hmi.get_hmi_settings.cache_clear()
    hmi._bucket.cache_clear()
    monkeypatch.setenv("HMI_WEB_BASE_URL", "")
    monkeypatch.setenv("HMI_VIEW_PER_MIN", "3")
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(hmi.router)
    app.dependency_overrides[hmi.get_view_backend] = Backend
    yield TestClient(app, raise_server_exceptions=False)
    hmi.get_hmi_settings.cache_clear()
    hmi._bucket.cache_clear()


def test_view_needs_a_valid_token_for_its_own_machine(view_client):
    c = view_client
    assert c.get(f"/hmi/view/{M1}").status_code == 401
    assert c.get(f"/hmi/view/{M1}", headers={"X-HMI-Token": "hmi_bad"}).status_code == 401
    other = c.get(f"/hmi/view/{uuid.uuid4()}", headers={"X-HMI-Token": "hmi_good"})
    assert other.status_code == 403 and other.json()["error"]["code"] == "FORBIDDEN"
    hmi._bucket.cache_clear()
    for _ in range(3):                                                  # 3 per minute per token in this test
        assert c.get(f"/hmi/view/{M1}", headers={"X-HMI-Token": "hmi_good"}).status_code == 200
    assert c.get(f"/hmi/view/{M1}", headers={"X-HMI-Token": "hmi_good"}).status_code == 429
    hmi._bucket.cache_clear()
    r = c.get(f"/hmi/view/{M1}", headers={"X-HMI-Token": "hmi_good", "Origin": "https://app.example.test"})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    v = r.json()
    assert v["read_only"] is True and v["refresh_seconds"] == 5
    assert v["fault_code"] == "101" and v["faults"][0]["first_checks"] == ["Bottle down"]
    assert v["faults"][0]["page"] == 42 and v["spares"][0]["on_shelf"] == 3
    inc = v["open_incident"]
    assert inc["url"] == f"https://app.example.test/incidents/{inc['id']}"
    assert len(inc["qr"]) == len(inc["qr"][0]) and set("".join(inc["qr"])) == {"0", "1"}
    assert "hmi_good" not in r.text


def test_view_without_origin_has_no_qr(view_client):
    r = view_client.get(f"/hmi/view/{M1}", headers={"X-HMI-Token": "hmi_good", "Origin": "javascript:alert(1)"})
    assert r.status_code == 200 and r.json()["open_incident"]["url"] is None and r.json()["open_incident"]["qr"] is None


def test_view_router_has_no_write_route_without_auth():
    """Every route that changes something needs a scope; the token route is GET only."""
    for route in hmi.router.routes:
        if route.path.startswith("/hmi/view"):
            assert route.methods == {"GET"}
        else:
            names = [d.call.__qualname__ for d in route.dependant.dependencies]
            assert any("require" in n or "dependency" in n for n in names), route.path


def test_qr_modules_are_deterministic():
    a = hmi.qr_modules("https://app.example.test/incidents/1")
    assert a == hmi.qr_modules("https://app.example.test/incidents/1") and len(a) >= 21


# ---- on a real database ------------------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.alarm_map')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0027_hmi_alarms.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("HMI Tenant A", "HMI Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def db_client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    hmi.get_hmi_settings.cache_clear()
    hmi._bucket.cache_clear()
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.hmi.get_engine", lambda: engine)
    c, who = make_client(hmi.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1],
                            scopes=frozenset({"plant:read", "plant:write", "ingest:write"}))
    return c, who


@pytest.fixture
def machine(engine, tenants):
    from store import lines, machines, plants, tenant_session

    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        m = machines.create(s, lines.create(s, plants.create(s, f"P {uuid.uuid4().hex[:5]}").id, "Line 1").id,
                            "Filler 3")
    return m.id


def test_alarm_map_upload_review_confirm(db_client, machine):
    c, _ = db_client
    up = c.post(f"/machines/{machine}/hmi/alarm-maps",
                files={"file": ("filler.xml", (FIX / "hmi_ftview_alarms.xml").read_bytes(), "text/xml")})
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["format"] == "factorytalk_view" and body["created"] == 4 and len(body["bad_rows"]) == 1
    assert body["review"]["proposed"] == 4 and set(body["review"]["unmatched_codes"]) == {"101", "104", "12", "301"}
    rows = c.get(f"/machines/{machine}/hmi/alarm-maps").json()["items"]
    assert [r["alarm_number"] for r in rows] == ["12", "101", "104", "301"]
    # collectors only get confirmed rows
    assert c.get("/collector/alarm-map", params={"machine_id": str(machine)}).json()["items"] == []
    row104 = next(r for r in rows if r["alarm_number"] == "104")
    p = c.patch(f"/machines/{machine}/hmi/alarm-maps/{row104['id']}", json={"fault_code": "E-104"})
    assert p.status_code == 200 and p.json()["fault_code"] == "E-104"
    conf = c.post(f"/machines/{machine}/hmi/alarm-maps/confirm", json={})
    assert conf.status_code == 200 and conf.json()["confirmed"] == 4 and conf.json()["review"]["proposed"] == 0
    items = c.get("/collector/alarm-map", params={"machine_id": str(machine)}).json()["items"]
    assert {(i["alarm_number"], i["fault_code"], i["bit"]) for i in items} >= {("104", "E-104", 3), ("101", "101", 0)}
    bad = c.post(f"/machines/{machine}/hmi/alarm-maps", files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "PARSER_HMI_INVALID"
    assert c.patch(f"/machines/{uuid.uuid4()}/hmi/alarm-maps/{row104['id']}",
                   json={"fault_code": "X"}).status_code == 404


def test_alarm_history_upload(db_client, machine):
    c, _ = db_client
    r = c.post(f"/machines/{machine}/hmi/alarm-history", data={"tz": "Europe/Berlin"},
               files={"file": ("log.csv", (FIX / "hmi_wincc_alarm_log.csv").read_bytes(), "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == 2 and r.json()["naive_times"] is False and r.json()["unmapped"] == ["1", "17"]


def test_tokens_view_and_sticker(db_client, machine, engine):
    c, who = db_client
    assert c.get(f"/machines/{machine}/hmi/settings").json()["auto_open_incident"] is True
    assert c.put(f"/machines/{machine}/hmi/settings", json={"auto_open_incident": False}).json()[
        "auto_open_incident"] is False
    made = c.post(f"/machines/{machine}/hmi/tokens", json={"label": "Line 1 HMI"})
    assert made.status_code == 201
    tok = made.json()
    assert tok["view_path"] == f"/hmi/{machine}?t={tok['token']}" and tok["prefix"] == tok["token"][:8]
    listed = c.get(f"/machines/{machine}/hmi/tokens").json()["items"]
    assert [t["id"] for t in listed] == [tok["id"]] and "token" not in listed[0]

    from store import live, tenant_session
    tid, uid = who.current.tenant_id, who.current.user_id
    with tenant_session(engine, tid, uid) as s:
        live.save_events(s, "opcua", machine, [live.StateEventIn("faulted", T0, "E-77", "Mystery fault")])
    v = c.get(f"/hmi/view/{machine}", headers={"X-HMI-Token": tok["token"]})
    assert v.status_code == 200, v.text
    assert v.json()["fault_code"] == "E-77" and v.json()["state"] == "faulted" and v.json()["notes"]
    assert c.get(f"/machines/{machine}/hmi/view").json()["fault_code"] == "E-77"

    pdf = c.post(f"/machines/{machine}/hmi/sticker.pdf", json={"web_base_url": "https://racklore.plant.local"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["cache-control"] == "no-store"
    assert c.post(f"/machines/{machine}/hmi/sticker.pdf", json={}).status_code == 422
    assert len(c.get(f"/machines/{machine}/hmi/tokens").json()["items"]) == 2

    rv = c.post(f"/machines/{machine}/hmi/tokens/{tok['id']}/revoke")
    assert rv.status_code == 200 and rv.json()["revoked_at"]
    assert c.get(f"/hmi/view/{machine}", headers={"X-HMI-Token": tok["token"]}).status_code == 401
    assert c.post(f"/machines/{uuid.uuid4()}/hmi/tokens/{tok['id']}/revoke").status_code == 404


def test_watchlist_routes_and_rls(db_client, machine, tenants):
    c, who = db_client
    r = c.post(f"/machines/{machine}/live-watch", json={"tags": ["Filler.Motor.Fault"], "ttl_minutes": 60})
    assert r.status_code == 200 and r.json()["items"][0]["reason"] == "manual"
    got = c.get("/collector/watchlist", params={"machine_id": str(machine)})
    assert got.status_code == 200 and [i["tag"] for i in got.json()["items"]] == ["Filler.Motor.Fault"]
    assert c.post(f"/machines/{machine}/live-watch", json={"tags": []}).status_code == 422

    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1],
                            scopes=frozenset({"plant:read", "plant:write", "ingest:write"}))
    assert c.get("/collector/watchlist", params={"machine_id": str(machine)}).status_code == 404
    assert c.get(f"/machines/{machine}/hmi/alarm-maps").status_code == 404
    assert c.post(f"/machines/{machine}/hmi/tokens", json={}).status_code == 404
    assert c.get(f"/machines/{machine}/hmi/view").status_code == 404
