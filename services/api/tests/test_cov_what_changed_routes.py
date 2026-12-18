"""Coverage for api.routes.what_changed (brief 267): the real gather() on Postgres. A line with a stop log, a PLC
change and a part swap; a line with only failure work orders; a line with nothing. 403 without ai:use, 404 for a line
of another company, 422 for a date in the future or too far back. AI is a FakeLLM, never the network."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import cov_pg
import pytest
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from sqlalchemy import text

from api.routes import what_changed as routes

TODAY = date(2026, 12, 10)
SCOPES = cov_pg.SCOPES | {"ai:use"}


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_whatchanged")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


def _ts(day: date, hour: int = 8) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def world(engine, tenants):
    a = tenants[0]
    plant, busy = cov_pg.plant_line(engine, a, "WC plant", "Busy line")
    _, orders_only = cov_pg.plant_line(engine, a, "WC plant 2", "Orders line")
    _, empty = cov_pg.plant_line(engine, a, "WC plant 3", "Empty line")
    _, other = cov_pg.plant_line(engine, tenants[1], "Other plant", "Other line")
    m1, m2 = str(uuid.uuid4()), str(uuid.uuid4())
    v1, v2 = str(uuid.uuid4()), str(uuid.uuid4())
    with engine.begin() as c:
        def run(sql, **p):
            c.execute(text(sql), p)
        run("insert into machine (id, tenant_id, line_id, name) values (:m, :t, :l, 'Filler')", m=m1, t=a.tid, l=busy)
        run("insert into machine (id, tenant_id, line_id, name) values (:m, :t, :l, 'Capper')", m=m2, t=a.tid, l=orders_only)
        # four base weeks of a small recurring stop, then a bigger spike this week
        for wk in range(5, 0, -1):
            for d in range(2):
                day = TODAY - timedelta(days=7 * wk + d)
                run("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, planned) "
                    "values (:t, :l, :m, :k, :s, :e, 'E-101', false)", t=a.tid, l=busy, m=m1, k=f"b{wk}{d}",
                    s=_ts(day), e=_ts(day) + timedelta(minutes=10))
        for d in range(5):
            day = TODAY - timedelta(days=d + 1)
            run("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, planned) "
                "values (:t, :l, :m, :k, :s, :e, 'E-101', false)", t=a.tid, l=busy, m=m1, k=f"w{d}",
                s=_ts(day), e=_ts(day) + timedelta(minutes=45))
        run("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, planned) "
            "values (:t, :l, :m, 'planned1', :s, :e, true)", t=a.tid, l=busy, m=m1, s=_ts(TODAY - timedelta(days=2)),
            e=_ts(TODAY - timedelta(days=2)) + timedelta(hours=1))
        # a PLC change this week, imported by a line member, with one changed rung
        run("insert into plc_version (id, tenant_id, machine_id, sha256, imported_by, note, imported_at) "
            "values (:v, :t, :m, repeat('a', 64), :u, 'first', :at)", v=v1, t=a.tid, m=m1, u=a.owner, at=_ts(TODAY - timedelta(days=30)))
        run("insert into plc_version (id, tenant_id, machine_id, sha256, imported_by, note, imported_at) "
            "values (:v, :t, :m, repeat('b', 64), :u, 'tuned the filler', :at)", v=v2, t=a.tid, m=m1, u=a.owner, at=_ts(TODAY - timedelta(days=4)))
        run("insert into plc_change (id, tenant_id, machine_id, from_version_id, to_version_id, summary) "
            "values (gen_random_uuid(), :t, :m, :f, :to, cast(:s as jsonb))", t=a.tid, m=m1, f=v1, to=v2,
            s=json.dumps({"rungs": [{"kind": "rung", "change": "modified", "after_number": 14, "citation": "Filler rung 14"},
                                     {"kind": "rung", "change": "removed", "before_number": 9, "citation": "Filler rung 9"},
                                     {"kind": "rung", "noise": True, "after_number": 2}, "junk"]}))
        run("insert into line_member (tenant_id, line_id, user_id, role, display_name) values (:t, :l, :u, 'viewer', 'J. Diaz')",
            t=a.tid, l=busy, u=a.owner)
        # a part swap work order on the busy line's machine
        run("insert into work_order (tenant_id, machine_id, external_id, opened_at, closed_at, raw_part_ref, wo_type) "
            "values (:t, :m, 'WO-1', :o, :c, 'FILLR-VALVE', 'corrective')", t=a.tid, m=m1,
            o=_ts(TODAY - timedelta(days=3)), c=_ts(TODAY - timedelta(days=3), 12))
        # the other line has failure work orders and no stop log
        for i in range(3):
            run("insert into work_order (tenant_id, machine_id, external_id, opened_at, closed_at, failure_code, downtime_minutes, wo_type) "
                "values (:t, :m, :x, :o, :c, 'F-7', 30, 'corrective')", t=a.tid, m=m2, x=f"WO-F{i}",
                o=_ts(TODAY - timedelta(days=i + 1)), c=_ts(TODAY - timedelta(days=i + 1), 12))
    return {"busy": busy, "orders": orders_only, "empty": empty, "other": other}


@pytest.fixture
def api(engine, tenants, world, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c.app.dependency_overrides[routes.get_what_changed_today] = lambda: TODAY
    c.app.dependency_overrides[routes.get_card_llm] = lambda: None
    cov_pg.act(who, tenants[0], scopes=SCOPES)
    return c, who


def test_stop_log_line_reads_stops_plc_change_and_part_swap(api, world):
    c, _ = api
    r = c.get(f"/lines/{world['busy']}/what-changed")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["stops_from"] == "stops" and b["line"] == "Busy line" and b["plant"] == "WC plant" and b["empty"] is None
    src = {s["key"]: s for s in b["sources"]}
    assert src["stops"]["rows"] >= 10                           # planned stops are left out
    assert src["plc_changes"]["rows"] == 1 and src["part_swaps"]["rows"] == 1 and src["members"]["rows"] == 1
    assert "Filler" in b["machine_ids"]
    assert "Read-only" in b["read_only_note"]
    assert b["result"]["card"]


def test_work_order_fallback_and_empty_line(api, world):
    c, _ = api
    wo = c.get(f"/lines/{world['orders']}/what-changed").json()
    assert wo["stops_from"] == "work_orders" and wo["sources"][0]["rows"] == 3 and wo["empty"] is None
    none = c.get(f"/lines/{world['empty']}/what-changed").json()
    assert none["stops_from"] == "none" and none["empty"] == routes.EMPTY
    assert none["sources"][0]["rows"] == 0


def test_as_of_bounds(api, world):
    c, _ = api
    url = f"/lines/{world['busy']}/what-changed"
    assert c.get(url, params={"as_of": "2026-12-11"}).status_code == 422
    assert c.get(url, params={"as_of": "2025-01-01"}).status_code == 422
    assert c.get(url, params={"as_of": "2026-12-03"}).status_code == 200
    assert c.get(url, params={"as_of": "not-a-date"}).status_code == 422


def test_suggestion_and_phrase_with_a_fake_model(api, world, monkeypatch):
    c, _ = api
    sug = c.get(f"/lines/{world['busy']}/what-changed/suggestion")
    assert sug.status_code == 200 and sug.json()["line_id"] == world["busy"]
    # without a model the card keeps the rule's own text
    plain = c.post(f"/lines/{world['busy']}/what-changed/phrase")
    assert plain.status_code == 200, plain.text
    assert plain.json()["text"] and plain.json()["rule_text"] and plain.json()["line_id"] == world["busy"]
    refs = c.get(f"/lines/{world['busy']}/what-changed").json()["result"]["card"]["driver_refs"]
    reply = LLMResponse(text=json.dumps({"text": "Filler stops rose this week.", "cites": refs[:1]}),
                        usage=Usage(input_tokens=10, output_tokens=5), model="fake-1")
    c.app.dependency_overrides[routes.get_card_llm] = lambda: FakeLLM([reply, reply, reply])
    with_model = c.post(f"/lines/{world['busy']}/what-changed/phrase")
    assert with_model.status_code == 200, with_model.text
    assert with_model.json()["ai_status"] in ("ok", "invalid_output") and with_model.json()["rule_text"]


def test_phrase_needs_ai_scope(api, world, tenants):
    c, who = api
    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.post(f"/lines/{world['busy']}/what-changed/phrase").status_code == 403
    assert c.get(f"/lines/{world['busy']}/what-changed").status_code == 200
    cov_pg.act(who, tenants[0], scopes=frozenset())
    assert c.get(f"/lines/{world['busy']}/what-changed").status_code == 403


def test_another_companys_line_is_404(api, world, tenants):
    c, who = api
    ghost = str(uuid.uuid4())
    assert c.get(f"/lines/{ghost}/what-changed").status_code == 404
    assert c.get(f"/lines/{world['other']}/what-changed").status_code == 404           # tenant A asks for B's line
    cov_pg.act(who, tenants[1], scopes=SCOPES)
    assert c.get(f"/lines/{world['busy']}/what-changed").status_code == 404
    assert c.get(f"/lines/{world['busy']}/what-changed/suggestion").status_code == 404
    assert c.post(f"/lines/{world['busy']}/what-changed/phrase").status_code == 404
    own = c.get(f"/lines/{world['other']}/what-changed")
    assert own.status_code == 200 and own.json()["stops_from"] == "none"


def test_usage_logging_never_fails_the_answer(monkeypatch):
    from types import SimpleNamespace

    from api import db

    routes._log_usage(None, SimpleNamespace(model=None, input_tokens=0, output_tokens=0), 5)     # nothing to record
    monkeypatch.setattr(db, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("no database")))
    p = SimpleNamespace(model="fake", input_tokens=10, output_tokens=5)
    routes._log_usage(SimpleNamespace(tenant_id="t"), p, 5)
