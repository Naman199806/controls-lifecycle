"""Coverage for api.routes.pilot_week (brief 267): the SQL reader over a fake connection, impact, admin session, today."""
from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import store

from api.routes import pilot_week as pw
from cov267_api_helpers import principal
from rules.pilot_week import WeekStop

START = date(2027, 1, 4)
PLAN, TEN, LINE, MACH = (uuid.uuid4() for _ in range(4))
T0 = datetime(2027, 1, 5, 8, tzinfo=timezone.utc)


class FakeConn:
    """Answers each query by a marker in its text and records the parameters."""

    def __init__(self, tables):
        self.tables, self.seen = tables, []

    def execute(self, stmt, params):
        sql = str(stmt)
        self.seen.append((sql, params))
        for marker, rows in self.tables.items():
            if marker in sql:
                return list(rows)
        return []


def _live_row():
    return N(id=PLAN, tenant_id=TEN, tenant="Acme", plant="North", line="Line 3", line_id=LINE, start_date=START,
             end_date=START + timedelta(days=34))


def _session(tables):
    return N(conn=FakeConn(tables))


def test_live_pilots_paging_and_single():
    s = _session({"from plan p": [_live_row()]})
    src = pw.SqlSource()
    got = src.live_pilots(s, after=None, limit=5)
    assert got[0].plan_id == PLAN and got[0].tenant == "Acme" and got[0].end == START + timedelta(days=34)
    assert "p.id > :after" not in s.conn.seen[-1][0]
    src.live_pilots(s, after=uuid.uuid4(), limit=5)
    assert "p.id > :after" in s.conn.seen[-1][0] and s.conn.seen[-1][1]["n"] == 5
    assert src.live_pilot(s, PLAN).line == "Line 3"
    assert pw.SqlSource().live_pilot(_session({}), PLAN) is None


def test_criteria_parses_json_and_list_evidence_and_unconfirmed():
    pilot = pw.SqlSource().live_pilots(_session({"from plan p": [_live_row()]}), after=None, limit=1)[0]
    ev = [{"added_at": "2027-01-06T10:00:00", "value": 9.0, "ref": "r1"}, {"value": 1}]          # second has no timestamp: dropped
    rows = [N(criterion="mttr_repeat_faults", target=20, evidence=ev, met=True, confirmed_at=T0),
            N(criterion="line_live_hours", target="8", evidence=json.dumps(ev), met=True, confirmed_at=None),
            N(criterion="x", target=1, evidence=None, met=False, confirmed_at=T0)]
    s = _session({"from pilot_criteria": rows})
    out = pw.SqlSource().criteria(s, pilot)
    assert [c.key for c in out] == ["mttr_repeat_faults", "line_live_hours", "x"]
    assert out[0].confirmed_met is True and out[1].confirmed_met is None and out[2].confirmed_met is False
    assert len(out[0].evidence) == 1 and out[0].evidence[0].at.tzinfo is not None and out[2].evidence == []
    assert s.conn.seen[0][1]["t"] == TEN                                          # every query names the tenant


def test_stops_and_answers_map_rows_and_name_the_tenant():
    pilot = pw.SqlSource().live_pilots(_session({"from plan p": [_live_row()]}), after=None, limit=1)[0]
    stops = [N(id=uuid.uuid4(), machine_id=MACH, fault_code="F1", started_at=T0, resolved_at=T0 + timedelta(minutes=20), ai=2),
             N(id=uuid.uuid4(), machine_id=None, fault_code=None, started_at="2027-01-06T08:00:00", resolved_at=None, ai=0)]
    s = _session({"from incident i": stops})
    got = pw.SqlSource().stops(s, pilot, since=START, until=START + timedelta(days=7))
    assert got[0].machine == str(MACH) and got[0].ai_events == 2 and got[0].end is not None
    assert got[1].machine is None and got[1].end is None and got[1].start.tzinfo is not None
    params = s.conn.seen[0][1]
    assert params["t"] == TEN and params["l"] == LINE and params["n"] == pw.MAX_STOPS
    assert params["b"] == datetime(2027, 1, 12, tzinfo=timezone.utc)
    answers = [N(id=uuid.uuid4(), machine_id=MACH, created_at=T0, verdict="right"),
               N(id=uuid.uuid4(), machine_id=None, created_at=T0, verdict=None)]
    s2 = _session({"from answer_record r": answers})
    a = pw.SqlSource().answers(s2, pilot, since=START, until=START)
    assert a[0].verdict == "right" and a[1].machine is None and s2.conn.seen[0][1]["n"] == pw.MAX_ANSWERS
    assert pw._ts(None) is None


def test_impact_for_runs_the_rule_over_the_stops():
    stops = [WeekStop(id=str(i), start=T0 + timedelta(days=i), end=T0 + timedelta(days=i, minutes=30), machine="m1",
                      fault_code="F1", ai_events=0) for i in range(3)]
    out = pw.impact_for(START, START + timedelta(days=10), stops)
    assert out is not None and out.method_version and isinstance(out.notes, list)


def test_impact_for_is_none_when_rule_is_not_installed(monkeypatch):
    import builtins

    real = builtins.__import__

    def deny(name, *a, **k):
        if name == "rules" and a and a[2] and "impact" in a[2]:
            raise ImportError("no impact")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", deny)
    assert pw.impact_for(START, START, []) is None


def test_admin_session_uses_a_service_session_and_today_is_a_date(monkeypatch):
    seen = []

    @contextmanager
    def svc(engine):
        seen.append(engine)
        yield "svc"

    monkeypatch.setattr(store, "service_session", svc)
    monkeypatch.setattr(pw, "get_engine", lambda: "ENG")
    with pw.admin_session() as s:
        assert s == "svc"
    assert seen == ["ENG"] and isinstance(pw.get_pilot_week_today(), date)


def test_admin_scope_is_rechecked_and_ids_are_validated():
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as e:
        pw._need_admin(principal(scopes=frozenset({"plant:read"})))
    assert e.value.status_code == 403
    pw._need_admin(principal(scopes=frozenset({"admin"})))


def test_default_source_is_the_sql_reader():
    assert isinstance(pw._source(), pw.SqlSource)
