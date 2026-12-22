"""Coverage for api.routes.table_import over an in-memory store.table_mappings (tenant-keyed). Synthetic fixtures from
tests/fixtures/tables. The SQL and RLS run in tests/test_table_import_routes_db.py on Postgres. FakeLLM only."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
import store.failure_codes as failure_codes
import store.table_mappings as tmap
from store.errors import StoreNotFound

from api.routes import table_import as routes
from cov267_api import install_session, make_client
from v3_harness import TENANT_A, TENANT_B, USER_B, principal

FIX = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "tables"
LINE, LINE_B = uuid4(), uuid4()
OWNER = {LINE: TENANT_A, LINE_B: TENANT_B}
MACHINES = [("m1", "Filler 1"), ("m2", "Capper 2"), ("m3", "Labeler 3"), ("m4", "Case Packer 4")]
NOW = datetime(2026, 11, 7, tzinfo=timezone.utc)


class Repo:
    def __init__(self):
        self.saved = {}
        self.calls = []

    def line_context(self, s, line_id):
        if OWNER.get(line_id) != s.tenant_id:
            raise StoreNotFound("line not found")
        return tmap.LineContext(line_id, "Line 3", "Plant", list(MACHINES), "es")

    def for_source(self, s, line_id, name):
        return self.saved.get((s.tenant_id, line_id, tmap.source_key(name)))

    def save(self, s, line_id, *, source_name, target, signature, headers, mapping, options=None):
        m = tmap.SavedMapping(id=uuid4(), line_id=line_id, source_name=source_name, target=target, signature=signature,
                              headers=list(headers), mapping=dict(mapping), options=dict(options or {}), confirmed_by=None,
                              confirmed_at=NOW)
        self.saved[(s.tenant_id, line_id, tmap.source_key(source_name))] = m
        return m

    def mark_used(self, s, mid, summary):
        self.calls.append(("used", mid, dict(summary)))

    def get(self, s, mid):
        for (t, _, _), m in self.saved.items():
            if t == s.tenant_id and m.id == mid:
                return m
        raise StoreNotFound("mapping not found")

    def list_for_line(self, s, line_id, *, cursor=None, limit=None):
        if OWNER.get(line_id) != s.tenant_id:
            raise StoreNotFound("line not found")
        items = [m for (t, l, _), m in self.saved.items() if t == s.tenant_id and l == line_id]
        return store.Page(items=items[:limit], next_cursor="more" if len(items) > limit else None)

    def delete(self, s, mid):
        m = self.get(s, mid)
        for k, v in list(self.saved.items()):
            if v is m:
                del self.saved[k]

    def _res(self, kind, n):
        return tmap.ImportResult(uuid4(), kind, n, n, 0)

    def save_stops(self, s, line_id, *, events, incidents, **kw):
        self.calls.append(("stops", len(events), len(incidents)))
        return tmap.ImportResult(uuid4(), "downtime", len(events), 1, len(incidents))

    def save_counts(self, s, line_id, *, runs, **kw):
        self.calls.append(("counts", len(runs)))
        return self._res("production", len(runs))

    def save_work_orders(self, s, line_id, *, orders, **kw):
        self.calls.append(("wo", len(orders)))
        return self._res("work_orders", len(orders))


@pytest.fixture
def env(monkeypatch):
    repo = Repo()
    monkeypatch.setattr(routes, "_repo", lambda: repo)
    monkeypatch.setattr(failure_codes, "aliases_for_line", lambda s, l: {})
    install_session(monkeypatch)
    c, who = make_client(routes.router)
    who.current = principal(scopes=who.current.scopes | {"ai:use"})     # AI mapping needs it (brief 321)
    c.app.dependency_overrides[routes.get_table_mapping_llm] = lambda: None
    return c, who, repo


def csv_file(name="sqlserver_stops.csv"):
    return {"file": (name, (FIX / name).read_bytes(), "text/csv")}


def mapping_for(c, line=LINE, name="sqlserver_stops.csv", **data):
    p = c.post(f"/lines/{line}/table-import/preview", files=csv_file(name), data={"use_ai": "false", **data}).json()
    return p, {col["header"]: col["field"] or "notes" for col in p["columns"]}


def test_preview_with_file_text_and_sheet_errors(env):
    c, _, _ = env
    r = c.post(f"/lines/{LINE}/table-import/preview", files=csv_file(), data={"use_ai": "false", "source_name": "  Stops log  "})
    assert r.status_code == 200, r.text
    assert r.json()["source_name"] == "Stops log" and r.json()["locale"] == "es"        # tenant default carried
    text = (FIX / "sqlserver_stops.csv").read_text()
    r = c.post(f"/lines/{LINE}/table-import/preview", data={"text": text, "use_ai": "false", "locale": "en-US", "target": "stops"})
    assert r.status_code == 200 and r.json()["locale"] == "en-US" and r.json()["target"] == "stops"
    assert c.post(f"/lines/{LINE}/table-import/preview", data={"text": "   "}).status_code == 422


def test_preview_other_tenant_and_scope(env):
    c, who, _ = env
    assert c.post(f"/lines/{LINE_B}/table-import/preview", files=csv_file()).status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.post(f"/lines/{LINE}/table-import/preview", files=csv_file()).status_code == 404
    assert c.get(f"/lines/{LINE}/table-mappings").status_code == 404
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.post(f"/lines/{LINE}/table-import/preview", files=csv_file()).status_code == 403
    assert c.post(f"/lines/{LINE}/table-import", files=csv_file()).status_code == 403
    assert c.delete(f"/table-mappings/{uuid4()}").status_code == 403
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get(f"/lines/{LINE}/table-mappings").status_code == 403


def test_bad_form_values(env):
    c, _, _ = env
    for url in ("table-import/preview", "table-import"):
        assert c.post(f"/lines/{LINE}/{url}", files=csv_file(), data={"mapping": "{not json"}).status_code == 422
        assert c.post(f"/lines/{LINE}/{url}", files=csv_file(), data={"mapping": "[1]"}).status_code == 422
        assert c.post(f"/lines/{LINE}/{url}", files=csv_file(), data={"mapping": '{"a": 1}'}).status_code == 422
        assert c.post(f"/lines/{LINE}/{url}", files=csv_file(), data={"duration_units": "{nope"}).status_code == 422
        assert c.post(f"/lines/{LINE}/{url}", files=csv_file(), data={"duration_units": '{"A": "fortnights"}'}).status_code == 422
        assert c.post(f"/lines/{LINE}/{url}", files=csv_file(), data={"ideal_cycle_seconds": "0"}).status_code == 422
        assert c.post(f"/lines/{LINE}/{url}", files=csv_file(), data={"target": "bananas"}).status_code == 422


def test_import_needs_a_confirmed_mapping_first(env):
    c, _, repo = env
    r = c.post(f"/lines/{LINE}/table-import", files=csv_file())
    assert r.status_code == 409 and "confirm the columns" in r.json()["detail"]
    assert c.post(f"/lines/{LINE_B}/table-import", files=csv_file(), data={"mapping": "{}"}).status_code == 404


def test_import_stops_saves_mapping_then_reuses_it(env):
    c, _, repo = env
    p, mapping = mapping_for(c)
    assert p["saved"]["status"] == "none"
    r = c.post(f"/lines/{LINE}/table-import", files=csv_file(), data={"mapping": json.dumps(mapping), "source_name": "Stops"})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["target"] == "stops" and b["imported"] == 5 and b["saved"] == "new" and b["used_saved_mapping"] is False
    assert repo.calls[0][0] == "stops" and any(call[0] == "used" for call in repo.calls)
    again = c.post(f"/lines/{LINE}/table-import", files=csv_file(), data={"source_name": "Stops"})
    assert again.status_code == 201 and again.json()["saved"] == "reused" and again.json()["used_saved_mapping"] is True
    updated = c.post(f"/lines/{LINE}/table-import", files=csv_file(), data={"mapping": json.dumps(mapping), "source_name": "Stops"})
    assert updated.json()["saved"] == "updated"
    not_saved = c.post(f"/lines/{LINE}/table-import", files=csv_file(), data={"mapping": json.dumps(mapping), "source_name": "Stops",
                                                                              "save_mapping": "false"})
    assert not_saved.json()["saved"] == "not_saved" and not_saved.json()["mapping_id"] is None
    pv = c.post(f"/lines/{LINE}/table-import/preview", files=csv_file(), data={"source_name": "Stops"}).json()
    assert pv["saved"]["status"] == "reused" and pv["no_questions"] is True
    other_target = c.post(f"/lines/{LINE}/table-import", files=csv_file(), data={"source_name": "Stops", "target": "work_orders"})
    assert other_target.status_code == 409


def test_import_mapping_errors(env):
    c, _, _ = env
    r = c.post(f"/lines/{LINE}/table-import", files=csv_file(), data={"mapping": json.dumps({"NotAHeader": "start"})})
    assert r.status_code == 422
    _, mapping = mapping_for(c)
    bad = {**mapping, "StartTime": "notes", "EndTime": "notes", "DurationSec": "notes"}
    assert c.post(f"/lines/{LINE}/table-import", files=csv_file(), data={"mapping": json.dumps(bad)}).status_code == 422


def test_import_production_needs_the_ideal_cycle(env):
    c, _, repo = env
    name = "mes_shift_report_totals.csv"
    p, mapping = mapping_for(c, name=name)
    assert p["target"] == "production" and p["needs"] == ["ideal_cycle_seconds"]
    r = c.post(f"/lines/{LINE}/table-import", files=csv_file(name), data={"mapping": json.dumps(mapping)})
    assert r.status_code == 422 and "ideal cycle time" in r.json()["detail"]
    ok = c.post(f"/lines/{LINE}/table-import", files=csv_file(name), data={"mapping": json.dumps(mapping), "ideal_cycle_seconds": "0.6",
                                                                           "source_name": "MES shift"})
    assert ok.status_code == 201, ok.text
    assert ok.json()["target"] == "production" and ok.json()["imported"] == 6 and ("counts", 6) in repo.calls
    reused = c.post(f"/lines/{LINE}/table-import", files=csv_file(name), data={"source_name": "MES shift"})
    assert reused.status_code == 201 and reused.json()["used_saved_mapping"] is True       # the cycle time was saved


def test_import_work_orders(env):
    c, _, repo = env
    text = "Work Order,Asset,Opened,Closed,Description\nWO-1,Filler 1,2026-11-02 06:00,2026-11-02 08:00,Belt\nWO-2,Capper 2,2026-11-03 06:00,2026-11-03 09:00,Cap\n"
    r = c.post(f"/lines/{LINE}/table-import/preview", data={"text": text, "use_ai": "false", "target": "work_orders", "source_name": "CMMS"})
    assert r.status_code == 200, r.text
    mapping = {col["header"]: col["field"] or "notes" for col in r.json()["columns"]}
    out = c.post(f"/lines/{LINE}/table-import", data={"text": text, "target": "work_orders", "mapping": json.dumps(mapping),
                                                       "source_name": "CMMS"})
    assert out.status_code == 201, out.text
    assert out.json()["target"] == "work_orders" and ("wo", 2) in repo.calls


def test_mappings_list_delete_and_isolation(env):
    c, who, repo = env
    _, mapping = mapping_for(c)
    for name in ("A log", "B log"):
        c.post(f"/lines/{LINE}/table-import", files=csv_file(), data={"mapping": json.dumps(mapping), "source_name": name})
    page = c.get(f"/lines/{LINE}/table-mappings", params={"limit": 1}).json()
    assert len(page["items"]) == 1 and page["next_cursor"] == "more"
    mid = page["items"][0]["id"]
    assert page["items"][0]["use_count"] == 0 and page["items"][0]["last_used_at"] is None
    assert c.get(f"/lines/{LINE}/table-mappings", params={"limit": 0}).status_code == 422
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.delete(f"/table-mappings/{mid}").status_code == 404
    who.current = principal()
    assert c.delete(f"/table-mappings/{mid}").status_code == 204
    assert c.delete(f"/table-mappings/{mid}").status_code == 404


def test_default_llm_degrades_to_none(monkeypatch):
    import ai.core.config as cfg

    monkeypatch.setattr(cfg, "get_llm", lambda: (_ for _ in ()).throw(RuntimeError("no provider")))
    assert routes.get_table_mapping_llm() is None
    sentinel = object()
    monkeypatch.setattr(cfg, "get_llm", lambda: sentinel)
    assert routes.get_table_mapping_llm() is sentinel


def test_log_usage_records_and_never_raises(monkeypatch):
    seen = []

    class Svc:
        def __enter__(self):
            return "svc"

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(store, "service_session", lambda engine: Svc())
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    monkeypatch.setattr(store.llm_call_log, "record", lambda svc, **kw: seen.append(kw))
    p = N(tenant_id=TENANT_A)
    routes._log_usage(p, "m", N(input_tokens=5, output_tokens=2), 10)
    routes._log_usage(p, None, N(input_tokens=5, output_tokens=2), 10)
    routes._log_usage(p, "m", N(input_tokens=0, output_tokens=0), 10)
    assert len(seen) == 1 and seen[0]["feature"]
    monkeypatch.setattr(store.llm_call_log, "record", lambda svc, **kw: (_ for _ in ()).throw(RuntimeError("db down")))
    routes._log_usage(p, "m", N(input_tokens=5, output_tokens=2), 10)       # swallowed


def test_preview_with_ai_logs_usage(env, monkeypatch):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Usage

    c, _, _ = env
    llm = FakeLLM([LLMResponse(text=json.dumps({"columns": [
        {"header": "StopID", "field": "notes", "reason": "row number"}, {"header": "EnteredBy", "field": "notes", "reason": "who"}]}),
        usage=Usage(50, 10), model="m")])
    c.app.dependency_overrides[routes.get_table_mapping_llm] = lambda: llm
    logged = []
    monkeypatch.setattr(routes, "_log_usage", lambda principal, model, usage, ms: logged.append(model))
    r = c.post(f"/lines/{LINE}/table-import/preview", files=csv_file(), data={"source_name": "AI"})
    assert r.status_code == 200 and r.json()["ai"]["status"] == "ok" and logged == ["m"]


def test_oversized_upload_is_413(env, monkeypatch):
    c, _, _ = env
    monkeypatch.setattr(routes, "MAX_BYTES", 10)
    assert c.post(f"/lines/{LINE}/table-import/preview", files=csv_file()).status_code == 413
    assert c.post(f"/lines/{LINE}/table-import/preview", data={"text": "a,b,c\n1,2,3\n"}).status_code == 413


def test_table_limit_error_is_413(env, monkeypatch):
    from parser.tables import TableLimitError

    c, _, _ = env
    monkeypatch.setattr(routes, "read_tables", lambda data, name: (_ for _ in ()).throw(TableLimitError("too many rows")))
    r = c.post(f"/lines/{LINE}/table-import/preview", files=csv_file())
    assert r.status_code == 413 and "too many rows" in r.json()["detail"]
