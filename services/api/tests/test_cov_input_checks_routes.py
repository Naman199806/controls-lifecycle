"""Coverage for api.routes.input_checks over an in-memory store.input_checks (tenant-keyed). The SQL and RLS run in
tests/test_input_checks_routes_db.py on Postgres."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
import store.input_checks as ics
from store.errors import StoreInvalidInput, StoreNotFound

from api.routes import input_checks as routes
from cov267_api import install_session, make_client
from v3_harness import TENANT_A, TENANT_B, USER_B, principal

T0 = datetime(2026, 11, 2, 6, 0, tzinfo=timezone.utc)
LINE, LINE_B, MACHINE, OTHER_MACHINE, PARAM = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
OWNER = {LINE: TENANT_A, LINE_B: TENANT_B}


class Rows(list):
    rows_total = None
    truncated = False
    summary = "Only the first rows were read."


class Repo:
    def __init__(self):
        self.imports = {}
        self.stops_hist = []
        self.decisions = {}
        self.recorded = []

    def line_name(self, s, line_id):
        if OWNER.get(line_id) != s.tenant_id:
            raise StoreNotFound("line not found")
        return "Line 4"

    def machines(self, s, ids):
        out = {MACHINE: ics.MachineInfo(MACHINE, "Filler", LINE, "Line 4"),
               OTHER_MACHINE: ics.MachineInfo(OTHER_MACHINE, "Capper", LINE_B, "Line 9")}
        return {i: out[i] for i in ids if i in out}

    def machines_named(self, s, names):
        return {"capper": [ics.MachineInfo(OTHER_MACHINE, "Capper", LINE_B, "Line 9")]}

    def stop_history(self, s, line_id, lo, hi):
        return self.stops_hist

    def rated_cycles(self, s, ids):
        return {MACHINE: 10.0}

    def parameters(self, s, ids):
        return {i: N(unit="C", name="Oven temp") for i in ids if i == PARAM}

    def parameter_history(self, s, pid, lo, hi):
        return [(T0 - timedelta(days=i), 100.0 + (i % 3)) for i in range(40)]

    def imports_for_line(self, s, line_id, *, cursor=None, limit=None):
        if OWNER.get(line_id) != s.tenant_id:
            raise StoreNotFound("line not found")
        items = [ics.ImportInfo("mes", uuid4(), "stops.csv", "downtime", T0, line_id, 3)]
        return store.Page(items=items, next_cursor="next" if cursor is None else None)

    def import_info(self, s, kind, import_id):
        got = self.imports.get(import_id)
        if got is None:
            raise StoreNotFound("import not found")
        return got["filename"], got["detail"], T0

    def import_stops(self, s, iid):
        return self.imports[iid]["rows"]

    import_counts = import_stops
    import_readings = import_stops

    def import_work_orders(self, s, iid):
        return self.imports[iid]["rows"]

    def decisions_for(self, s, kind, ids):
        return {i: self.decisions[i] for i in ids if i in self.decisions}

    def decide(self, s, **kw):
        if kw["record_id"] == "missing":
            raise StoreNotFound("record not found")
        d = ics.Decision(id=uuid4(), line_id=LINE, record_kind=kw["record_kind"], record_id=kw["record_id"],
                         import_kind=kw["import_kind"], import_id=kw["import_id"], rules=kw["rules"], decision=kw["decision"],
                         old_value=1.0, new_value=kw["value"], note=kw["note"], decided_by=None, decided_at=T0)
        self.decisions[kw["record_id"]] = d
        return d

    def excluded_stop_starts(self, s, line_id):
        return [(uuid4(), T0)]


@pytest.fixture
def env(monkeypatch):
    repo = Repo()
    for n in ("line_name", "machines", "machines_named", "stop_history", "rated_cycles", "parameters", "parameter_history",
              "imports_for_line", "import_info", "import_stops", "import_counts", "import_readings", "import_work_orders",
              "decisions_for", "decide", "excluded_stop_starts"):
        monkeypatch.setattr(ics, n, getattr(repo, n))
    install_session(monkeypatch)
    c, who = make_client(routes.router)
    return c, who, repo


def iso(t):
    return t.isoformat()


def add_import(repo, detail, rows, kind="mes"):
    iid = uuid4()
    repo.imports[iid] = {"filename": "x.csv", "detail": detail, "rows": rows}
    return iid


# ---- before saving ---------------------------------------------------------------------------------------------

def test_before_save_stops_readings_counts(env):
    c, _, repo = env
    repo.stops_hist = [ics.StopRow(uuid4(), LINE, MACHINE, None, T0 - timedelta(days=i + 1), T0 - timedelta(days=i + 1) + timedelta(minutes=10 + i),
                                   i, False) for i in range(30)]
    body = {
        "stops": [{"machine_id": str(MACHINE), "start": iso(T0), "minutes": 900},
                  {"start": iso(T0), "end": iso(T0 - timedelta(minutes=5)), "ref": "bad"},
                  {"machine_id": str(OTHER_MACHINE), "start": iso(T0), "end": iso(T0 + timedelta(minutes=5))},
                  {"start": iso(T0)}],
        "readings": [{"parameter_id": str(PARAM), "ts": iso(T0), "value": 5000}, {"parameter_id": str(PARAM), "ts": iso(T0), "value": -900}],
        "counts": [{"machine_id": str(MACHINE), "start": iso(T0), "end": iso(T0 + timedelta(minutes=1)), "good": 500, "scrap": 5},
                   {"start": iso(T0), "end": iso(T0 + timedelta(minutes=1)), "good": 1}]}
    r = c.post(f"/lines/{LINE}/input-checks", json=body)
    assert r.status_code == 200, r.text
    b = r.json()
    rules = {f["rule"] for f in b["flags"]}
    assert {"stop_too_long", "end_before_start", "count_above_rated"} <= rules and b["checked"] >= 8
    assert any(f["kind"] == "reading" for f in b["flags"])
    assert any("Oven temp" in f["message"] for f in b["flags"] if f["kind"] == "reading")   # named, not the parameter id
    empty = c.post(f"/lines/{LINE}/input-checks", json={}).json()
    assert empty["checked"] == 0 and empty["flags"] == [] and empty["notes"] == []


def test_before_save_errors(env):
    c, who, _ = env
    assert c.post(f"/lines/{LINE}/input-checks", json={"stops": [{"machine_id": str(uuid4()), "start": iso(T0)}]}).status_code == 404
    assert c.post(f"/lines/{LINE}/input-checks", json={"readings": [{"parameter_id": str(uuid4()), "ts": iso(T0), "value": 1}]}).status_code == 404
    assert c.post(f"/lines/{uuid4()}/input-checks", json={}).status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.post(f"/lines/{LINE}/input-checks", json={}).status_code == 404
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.post(f"/lines/{LINE}/input-checks", json={}).status_code == 403
    assert c.get(f"/lines/{LINE}/input-checks/excluded").status_code == 403


# ---- imports ---------------------------------------------------------------------------------------------------

def test_list_imports_pages_and_isolates(env):
    c, who, _ = env
    r = c.get(f"/lines/{LINE}/input-checks/imports")
    assert r.status_code == 200 and r.json()["items"][0]["rows"] == 3 and r.json()["next_cursor"] == "next"
    assert c.get(f"/lines/{LINE}/input-checks/imports", params={"cursor": "x"}).json()["next_cursor"] is None
    assert c.get(f"/lines/{LINE}/input-checks/imports", params={"limit": 0}).status_code == 422
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/lines/{LINE}/input-checks/imports").status_code == 404


def stop_row(i, minutes, machine_id=MACHINE, ref=None, planned=False, line=LINE):
    return ics.StopRow(uuid4(), line, machine_id, ref, T0 + timedelta(days=i), T0 + timedelta(days=i, minutes=minutes), i + 2, planned)


def test_import_flags_for_downtime_stops_and_decisions(env):
    c, _, repo = env
    rows = Rows([stop_row(i, 20) for i in range(25)] + [stop_row(30, 900), stop_row(31, 30, None, "Capper"),
                                                          stop_row(32, 30, None, "Nobody"), stop_row(33, 30, planned=True),
                                                          stop_row(34, 30, line=LINE_B)])
    rows.rows_total = 40
    rows.truncated = True
    iid = add_import(repo, "downtime", rows)
    b = c.get(f"/lines/{LINE}/input-checks/imports/mes/{iid}").json()
    assert b["kind"] == "mes" and b["checked"] == 28 and b["flagged"] >= 1 and b["rows_total"] == 40
    assert "Only the first rows were read." in b["notes"]
    assert b["decisions"]["undecided"] == b["flagged"]
    first = b["rows"][0]
    d = c.post("/input-checks/decisions", json={"record_kind": "stop", "record_id": first["record_id"], "decision": "exclude",
                                                "rules": ["stop_too_long"], "note": "typo", "import_kind": "mes",
                                                "import_id": str(iid)})
    assert d.status_code == 200 and d.json()["decision"] == "exclude"
    again = c.get(f"/lines/{LINE}/input-checks/imports/mes/{iid}").json()
    assert again["decisions"]["exclude"] == 1 and again["rows"][0]["decision"]["decision"] == "exclude"


def test_import_flags_for_counts_work_orders_and_readings(env):
    c, _, repo = env
    counts = Rows([ics.CountRow(uuid4(), LINE, MACHINE, T0, T0 + timedelta(minutes=1), 500, 10, 10.0, 2),
                   ics.CountRow(uuid4(), LINE, None, T0, T0 + timedelta(minutes=1), 1, 0, 0.0, None),
                   ics.CountRow(uuid4(), LINE_B, MACHINE, T0, T0 + timedelta(minutes=1), 500, 10, 10.0, 3)])
    counts.rows_total = 3
    cid = add_import(repo, "production", counts)
    b = c.get(f"/lines/{LINE}/input-checks/imports/mes/{cid}").json()
    assert b["flagged"] == 1 and b["rows"][0]["record_kind"] == "count" and b["rows"][0]["value_unit"] == "parts"

    def wo(minutes=None, opened=T0, closed=None, ext="WO-1"):
        return ics.WorkOrderRow(uuid4(), MACHINE, opened, closed, minutes, ext, 5)

    wos = Rows([(wo(5000), LINE), (wo(20, closed=T0 - timedelta(days=1)), LINE), (wo(None, opened=None), LINE),
                (wo(30, ext=None), LINE), (wo(30), LINE_B)])
    wid = add_import(repo, "work_orders", wos)
    b = c.get(f"/lines/{LINE}/input-checks/imports/work_orders/{wid}").json()
    assert b["checked"] == 4 and any("Work orders are checked" in n for n in b["notes"])
    assert b["rows"] and b["rows"][0]["record_kind"] == "work_order"
    empty = add_import(repo, "work_orders", Rows([]))
    assert c.get(f"/lines/{LINE}/input-checks/imports/work_orders/{empty}").json()["rows"] == []

    readings = Rows([ics.ReadingRow(PARAM, "Oven temp", "C", MACHINE, T0 - timedelta(hours=i), 100.0, i) for i in range(5)]
                    + [ics.ReadingRow(PARAM, "Oven temp", "C", MACHINE, T0 + timedelta(hours=1), 5000.0, 9),
                       ics.ReadingRow(PARAM, "Other", "C", OTHER_MACHINE, T0, 1.0, 10)])
    rid = add_import(repo, "process", readings)
    b = c.get(f"/lines/{LINE}/input-checks/imports/process/{rid}").json()
    assert b["checked"] == 6 and b["flagged"] >= 1 and b["rows"][0]["record_kind"] == "reading"


def test_import_truncates_rows_shown(env, monkeypatch):
    c, _, repo = env
    monkeypatch.setattr(routes, "MAX_ROWS_SHOWN", 2)
    iid = add_import(repo, "production", Rows([ics.CountRow(uuid4(), LINE, MACHINE, T0, T0 + timedelta(minutes=1), 500, 10, 10.0, i)
                                                for i in range(4)]))
    b = c.get(f"/lines/{LINE}/input-checks/imports/mes/{iid}").json()
    assert b["flagged"] == 4 and len(b["rows"]) == 2 and b["truncated"] is True


def test_import_errors(env):
    c, who, repo = env
    assert c.get(f"/lines/{LINE}/input-checks/imports/mes/{uuid4()}").status_code == 404
    assert c.get(f"/lines/{LINE}/input-checks/imports/other/{uuid4()}").status_code == 422
    assert c.get(f"/lines/{LINE}/input-checks/imports/mes/not-a-uuid").status_code == 422
    iid = add_import(repo, "downtime", Rows([]))
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/lines/{LINE}/input-checks/imports/mes/{iid}").status_code == 404


# ---- decisions and excluded -----------------------------------------------------------------------------------

def test_decisions_validation_and_scope(env):
    c, who, _ = env
    ok = {"record_kind": "stop", "record_id": "r1", "decision": "keep"}
    assert c.post("/input-checks/decisions", json=ok).status_code == 200
    assert c.post("/input-checks/decisions", json={**ok, "decision": "fix", "value": 5.0}).json()["new_value"] == 5.0
    assert c.post("/input-checks/decisions", json={**ok, "decision": "fix"}).status_code == 422
    assert c.post("/input-checks/decisions", json={**ok, "value": 3}).status_code == 422
    assert c.post("/input-checks/decisions", json={**ok, "record_id": "missing"}).status_code == 404
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.post("/input-checks/decisions", json=ok).status_code == 403


def test_excluded(env):
    c, _, _ = env
    b = c.get(f"/lines/{LINE}/input-checks/excluded").json()
    assert b["stops"] == 1 and len(b["stop_ids"]) == 1 and "excluded by a person" in b["note"]


def test_pure_helpers():
    naive = datetime(2026, 1, 1, 12, 0)
    assert routes._utc(naive).tzinfo is not None and routes._utc(T0) == T0
