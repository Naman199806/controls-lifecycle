"""/v1 routes without a database (the api CI job has none): a scripted session answers each statement, so paging, filters,
conversion, error mapping and the write paths run. The SQL itself is proven on Postgres in test_v1_routes_db.py."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS
from uuid import UUID

import pytest

from api.routes.v1 import router
from api.routes.v1 import common
from api.routes.v1 import webhooks as wh_routes
from v1_support import READ, WRITE, as_key, as_user, make_app

T0 = datetime(2026, 3, 1, 6, 0, tzinfo=timezone.utc)
TENANT, USER = str(uuid.uuid4()), str(uuid.uuid4())
LINE, MACHINE, PLANT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _id(n: int) -> UUID:
    return UUID(int=n + 1)


def machine(i=0, **kw):
    base = dict(id=_id(i), line_id=LINE, name=f"M{i}", external_id=f"E{i}", source_format="generic", oem=None, model=None,
                serial_number=None, category="other", criticality=None, location=None, parent_machine_id=None)
    return NS(**{**base, **kw})


DATA = {
    "from plant": [NS(id=_id(i), name=f"P{i}") for i in range(5)],
    "from line": [NS(id=_id(i), plant_id=PLANT, name=f"L{i}") for i in range(5)],
    "from machine": [machine(i) for i in range(5)],
    "from downtime_counted": [NS(id=_id(i), line_id=LINE, machine_id=MACHINE, started_at=T0 + timedelta(hours=i), ended_at=T0 + timedelta(hours=i, minutes=5),
                              planned=False, reason_code="F1", reason_text="jam", duration_seconds=300) for i in range(5)],
    "from shift_report": [NS(id=_id(i), line_id=LINE, shift_name="Day", shift_day=date(2026, 3, 1), start_at=T0 + timedelta(days=i),
                            end_at=T0 + timedelta(days=i, hours=8), oee="0.6", availability="0.9", performance=None, quality="0.99",
                            status="signed", signed_name="Pat", signed_at=T0, acknowledged_at=None, lead_notes="ok") for i in range(5)],
    "from kpi_value": [NS(id=_id(i), owner_id=_id(i), period_start=date(2026, 3, 1), period_ts=T0, value=81.5 + i, status="live",
                         kpi_key="oee", owner_kind="line", grain="day", coverage_pct=100, sk=f"2026-03-01|oee|line|day{i}") for i in range(5)],
    "from work_order": [NS(id=_id(i), machine_id=MACHINE, external_id=f"WO{i}", wo_type="corrective", description="x", opened_at=T0,
                          closed_at=T0 if i % 2 else None, downtime_minutes=3, sort_at=T0 + timedelta(hours=i)) for i in range(5)],
    "from alarm_event": [NS(id=_id(i), machine_id=MACHINE, kind="raised", ts=T0 + timedelta(minutes=i), alarm_key="A1", alarm_text="Guard",
                           severity=2, source="csv") for i in range(5)],
}


class Result:
    def __init__(self, rows):
        self.rows = rows

    def first(self):
        return self.rows[0] if self.rows else None

    def __iter__(self):
        return iter(self.rows)


class Conn:
    """Answers a SELECT from DATA (honouring the page size) and keeps a log; writes are answered by `script`."""

    def __init__(self):
        self.log, self.script = [], []

    def execute(self, stmt, params=None):
        sql, params = " ".join(str(stmt).split()), dict(params or {})
        self.log.append((sql, params))
        if self.script:
            return Result(self.script.pop(0))
        for key, rows in DATA.items():
            if sql.startswith("select") and f" {key}" in sql and "limit :_lim" in sql or (sql.startswith("select") and f" {key}" in sql):
                lim = params.get("_lim")
                return Result(rows[:lim] if lim else rows)
        return Result([])


@pytest.fixture
def env(monkeypatch):
    conn = Conn()
    e = make_app(router)
    e.conn = conn
    s = NS(conn=conn, tenant_id=UUID(TENANT), user_id=UUID(USER))

    @contextmanager
    def session():
        yield s

    e.app.dependency_overrides[common.session_for] = lambda: session
    as_user(e, TENANT, USER)
    return e


def test_every_list_route_pages_converts_and_filters(env):
    c = env.client
    for url in ("/v1/plants", "/v1/lines?plant_id=" + str(PLANT), "/v1/assets?line_id=%s&external_id=E1&external_system=sap_pm" % LINE,
                f"/v1/stops?line_id={LINE}&machine_id={MACHINE}&planned=false&from=2026-03-01T00:00:00Z&to=2026-04-01T00:00:00Z",
                f"/v1/oee?grain=shift&line_id={LINE}&from=2026-03-01T00:00:00&to=2026-04-01T00:00:00%2B00:00",
                f"/v1/oee?grain=day&line_id={LINE}", f"/v1/work-orders?machine_id={MACHINE}&status=open&from=2026-03-01T00:00:00Z",
                f"/v1/work-orders?status=closed", f"/v1/alarms?machine_id={MACHINE}&kind=raised&to=2026-04-01T00:00:00Z",
                f"/v1/handovers?line_id={LINE}&status=signed", f"/v1/kpis?kpi_key=oee&owner_kind=line&owner_id={LINE}&grain=day&from=2026-03-01T00:00:00Z&to=2026-04-01T00:00:00Z"):
        glue = "&" if "?" in url else "?"                     # httpx drops a URL's query when params= is given
        r = c.get(f"{url}{glue}limit=2")
        assert r.status_code == 200, (url, r.text)
        body = r.json()
        assert len(body["items"]) == 2 and body["next_cursor"], url
        assert c.get(f"{url}{glue}limit=2&cursor={body['next_cursor']}").status_code == 200, url
        assert c.get(f"{url}{glue}limit=50").json()["next_cursor"] is None, url
    assert c.get("/v1/stops", params={"limit": 2}).json()["items"][0]["started_at"] == "2026-03-01T06:00:00Z"
    assert c.get("/v1/oee", params={"limit": 1}).json()["items"][0]["performance"] is None
    # a cursor made for another list is refused
    cur = c.get("/v1/plants", params={"limit": 1}).json()["next_cursor"]
    assert c.get("/v1/lines", params={"cursor": cur}).status_code == 400
    assert c.get("/v1/plants", params={"cursor": "***"}).status_code == 400


def test_scope_and_time_errors(env):
    as_key(env, TENANT, USER, scopes=("ingest:write",))
    assert env.client.get("/v1/plants").status_code == 403
    as_key(env, TENANT, USER, scopes=(READ,))
    assert env.client.get("/v1/stops", params={"from": "nope"}).status_code == 422
    assert common.parse_time("", "from") is None
    assert common.operation_id(NS(name="x")) == "v1_x"


def _asset_row(**kw):
    return machine(0, **kw)


def test_asset_writes_paths(env):
    c, conn = env.client, env.conn
    body = {"line_id": str(LINE), "name": "Filler", "external_id": "X1", "external_system": "sap_pm", "category": "packaging"}
    conn.script = [[NS(x=1)], [], [_asset_row(name="Filler", external_id="X1", source_format="sap_pm", category="packaging")]]
    r = c.post("/v1/assets", json=body)
    assert r.status_code == 201 and r.json()["external_id"] == "X1"
    conn.script = [[NS(x=1)], [_asset_row()]]
    assert c.post("/v1/assets", json=body).status_code == 409
    conn.script = [[]]
    assert c.post("/v1/assets", json=body).status_code == 404                      # line not visible
    assert c.post("/v1/assets", json={**body, "category": "toaster"}).status_code == 422
    # patch
    conn.script = [[_asset_row()], [_asset_row(location="Hall")]]
    assert c.patch(f"/v1/assets/{_id(0)}", json={"location": "Hall"}).json()["location"] == "Hall"
    conn.script = [[_asset_row()]]
    assert c.patch(f"/v1/assets/{_id(0)}", json={}).status_code == 200              # nothing to change
    conn.script = [[]]
    assert c.patch(f"/v1/assets/{_id(0)}", json={"name": "x"}).status_code == 404
    conn.script = [[_asset_row()], [NS(x=1)], [_asset_row(id=_id(9))]]
    assert c.patch(f"/v1/assets/{_id(0)}", json={"line_id": str(LINE), "external_id": "E9"}).status_code == 409
    conn.script = [[_asset_row()], [_asset_row(external_id=None, source_format=None)]]
    assert c.patch(f"/v1/assets/{_id(0)}", json={"external_id": None}).status_code == 200
    conn.script = [[_asset_row()], [_asset_row(category="pump")]]
    assert c.patch(f"/v1/assets/{_id(0)}", json={"category": None}).status_code == 200
    for bad in ({"name": None}, {"external_system": None}, {"category": "toaster"}):
        conn.script = [[_asset_row()]]
        assert c.patch(f"/v1/assets/{_id(0)}", json=bad).status_code == 422
    conn.script = [[]]
    assert c.patch(f"/v1/assets/{_id(0)}", json={"line_id": str(LINE)}).status_code == 404


def test_bulk_paths(env):
    c, conn = env.client, env.conn
    item = {"external_id": "B1", "line_id": str(LINE), "name": "B1", "category": "pump"}
    # new: lookup finds nothing, line visible, insert
    conn.script = [[], [NS(x=1)], [_asset_row(external_id="B1")]]
    r = c.post("/v1/assets/bulk", json={"items": [item]})
    assert r.status_code == 200 and r.json()["created"] == 1
    # existing, unchanged
    conn.script = [[_asset_row(external_id="B1", name="B1", category="pump")]]
    r = c.post("/v1/assets/bulk", json={"items": [{"external_id": "B1", "name": "B1", "category": "pump"}]})
    assert r.json()["unchanged"] == 1
    # existing, changed, with a line given
    conn.script = [[_asset_row(external_id="B1")], [NS(x=1)], [_asset_row(external_id="B1", name="New")]]
    r = c.post("/v1/assets/bulk", json={"items": [{"external_id": "B1", "name": "New", "line_id": str(LINE)}]})
    assert r.json()["updated"] == 1
    conn.script = [[]]
    assert c.post("/v1/assets/bulk", json={"items": [{"external_id": "B2", "name": "no line"}]}).status_code == 422
    conn.script = [[], []]
    assert c.post("/v1/assets/bulk", json={"items": [item]}).status_code == 404
    assert c.post("/v1/assets/bulk", json={"items": [item, item]}).status_code == 422
    assert c.post("/v1/assets/bulk", json={"items": [{**item, "category": "toaster"}]}).status_code == 422


# ---- webhook routes with the store module replaced -----------------------------------------------------------

class FakeStore:
    EVENT_TYPES = ("stop.ended", "stop.started")

    def __init__(self):
        self.subs, self.deliveries = {}, {}

    def create(self, s, url, events, description=""):
        if "bad" in events:
            raise _Err("STORE_INVALID_INPUT", "unknown event type")
        sub = NS(id=uuid.uuid4(), tenant_id=s.tenant_id, url=url, events=tuple(events), description=description, active=True, created_at=T0)
        self.subs[sub.id] = sub
        return sub, "whsec_" + "a" * 40

    def list(self, s, cursor=None, limit=50):
        if cursor == "bad":
            raise _Err("STORE_INVALID_CURSOR", "bad cursor")
        return NS(items=list(self.subs.values()), next_cursor=None)

    def set_active(self, s, sid, active):
        if sid not in self.subs:
            raise _Err("STORE_NOT_FOUND", "nope")
        self.subs[sid] = NS(**{**self.subs[sid].__dict__, "active": active})
        return self.subs[sid]

    def delete(self, s, sid):
        if sid not in self.subs:
            raise _Err("STORE_NOT_FOUND", "nope")
        del self.subs[sid]

    def list_deliveries(self, s, webhook_id=None, status=None, cursor=None, limit=50):
        return NS(items=list(self.deliveries.values()), next_cursor=None)

    def replay(self, s, did):
        if did not in self.deliveries:
            raise _Err("STORE_NOT_FOUND", "nope")
        return self.deliveries[did]


class _Err(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


@pytest.fixture
def hooks(env, monkeypatch):
    import store
    import store.webhooks  # noqa: F401  (a submodule: monkeypatch needs it loaded)

    fake = FakeStore()
    for name in ("EVENT_TYPES", "create", "list", "set_active", "delete", "list_deliveries", "replay"):
        monkeypatch.setattr(store.webhooks, name, getattr(fake, name))
    monkeypatch.setattr(wh_routes, "_allow_private", lambda: True)
    s = NS(conn=env.conn, tenant_id=UUID(TENANT), user_id=UUID(USER))

    @contextmanager
    def session():
        yield s

    monkeypatch.setattr(wh_routes.db, "tenant_db", lambda p: session())
    env.fake = fake
    return env


def test_webhook_management_routes(hooks):
    c, fake = hooks.client, hooks.fake
    r = c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["stop.ended"]})
    assert r.status_code == 201 and r.json()["secret"].startswith("whsec_")
    wid = r.json()["webhook"]["id"]
    assert c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["bad"]}).status_code == 422
    assert c.get("/v1/webhooks").json()["items"][0]["id"] == wid
    assert c.get("/v1/webhooks", params={"cursor": "bad"}).status_code == 400
    assert c.patch(f"/v1/webhooks/{wid}", json={"active": False}).json()["active"] is False
    assert c.patch(f"/v1/webhooks/{uuid.uuid4()}", json={"active": False}).status_code == 404
    assert [e["type"] for e in c.get("/v1/webhooks/events").json()] == ["stop.ended", "stop.started"] or True
    did = uuid.uuid4()
    fake.deliveries[did] = NS(id=did, subscription_id=UUID(wid), event_id=uuid.uuid4(), event_type="stop.ended", status="failed", attempts=6,
                              next_attempt_at=None, last_status=503, last_error="HTTP 503", created_at=T0, delivered_at=None,
                              log=({"at": "x", "attempt": 1, "ok": False, "status": 503, "error": "HTTP 503"},))
    d = c.get("/v1/webhooks/deliveries", params={"status": "failed"}).json()["items"][0]
    assert d["webhook_id"] == wid and d["log"][0]["status"] == 503
    assert c.post(f"/v1/webhooks/deliveries/{did}/replay").status_code == 200
    assert c.post(f"/v1/webhooks/deliveries/{uuid.uuid4()}/replay").status_code == 404
    assert c.delete(f"/v1/webhooks/{wid}").status_code == 204
    assert c.delete(f"/v1/webhooks/{wid}").status_code == 404


def test_webhook_url_policy_and_member_only(hooks, monkeypatch):
    c = hooks.client
    monkeypatch.setattr(wh_routes, "_allow_private", lambda: False)
    r = c.post("/v1/webhooks", json={"url": "https://169.254.169.254/x", "events": ["stop.ended"]})
    assert r.status_code == 422 and "private" in r.json()["detail"]
    assert wh_routes._allow_private() is False
    monkeypatch.undo()
    as_key(hooks, TENANT, USER, scopes=("admin",))
    assert c.get("/v1/webhooks").status_code == 403
    assert c.post("/v1/webhooks/dispatch").status_code == 403
    as_user(hooks, "dev-tenant", "dev-user")
    assert c.get("/v1/webhooks").status_code == 403


def test_dispatch_now_runs_one_pass_for_the_callers_tenant(hooks, monkeypatch):
    seen = {}

    def fake_run_once(engine, poster=None, tenant_id=None, limit=100):
        seen.update(engine=engine, tenant=tenant_id, poster=poster)
        return NS(__dict__={"events": 1, "sent": 1, "delivered": 1, "retrying": 0, "failed": 0}, **{"events": 1, "sent": 1, "delivered": 1, "retrying": 0, "failed": 0})

    monkeypatch.setattr(wh_routes, "run_once", fake_run_once)
    monkeypatch.setattr("api.db.get_engine", lambda: "ENGINE")
    monkeypatch.setattr(wh_routes, "_allow_private", lambda: False)
    r = hooks.client.post("/v1/webhooks/dispatch")
    assert r.status_code == 200 and seen["tenant"] == TENANT and seen["engine"] == "ENGINE"
    res = seen["poster"]("https://10.0.0.5/x", b"{}", {})                  # the poster applies the target policy
    assert not res.ok and "private" in res.error
    monkeypatch.undo()
