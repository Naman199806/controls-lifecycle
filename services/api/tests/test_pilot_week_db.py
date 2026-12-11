"""Weekly pilot check-in reads (brief 147) on a real Postgres with every migration applied: live pilots across
tenants, criteria evidence, stops with AI suggestions, answers with their latest verdict, all scoped to the tenant.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise. Data is synthetic.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
START = date(2027, 1, 4)


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    return url


@pytest.fixture(scope="module")
def engine():
    sys.path.insert(0, str(REPO))
    from tests.load.localdb import migrate, sqlalchemy_url
    from store import make_engine

    sys.path.insert(0, str(REPO / "tests" / "stack"))
    from fresh_db import fresh_database

    # A database of its own (brief 166): leftovers from another run or suite never change what this test sees.
    with fresh_database(_url(), "api_pilot_week") as url:
        migrate(url)
        eng = make_engine(sqlalchemy_url(url))
        yield eng
        eng.dispose()


def _t(day: int, hour: int = 10) -> datetime:
    return datetime.combine(START + timedelta(days=day - 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=hour)


def _seed(conn, *, status: str = "active") -> dict:
    ids = {k: uuid.uuid4() for k in ("tenant", "plant", "line", "machine", "plan", "user", "user2")}
    x = lambda sql, **p: conn.execute(text(sql), p)  # noqa: E731
    x("insert into auth.users (id) values (:a), (:b)", a=ids["user"], b=ids["user2"])
    x("insert into tenant (id, name) values (:id, 'Synthetic Foods')", id=ids["tenant"])
    x("insert into plant (id, tenant_id, name) values (:id, :t, 'Plant North')", id=ids["plant"], t=ids["tenant"])
    x("insert into line (id, tenant_id, plant_id, name) values (:id, :t, :p, 'Filler line 3')",
      id=ids["line"], t=ids["tenant"], p=ids["plant"])
    x("insert into machine (id, tenant_id, line_id, name, category) values (:id, :t, :l, 'Filler', 'other')",
      id=ids["machine"], t=ids["tenant"], l=ids["line"])
    x("insert into plan (id, tenant_id, plant_id, line_id, kind, lines, start_date, end_date, status, amount, "
      "calculator_version) values (:id, :t, :p, :l, 'pilot', 1, :sd, :ed, :st, 0, 'test')",
      id=ids["plan"], t=ids["tenant"], p=ids["plant"], l=ids["line"], sd=START, ed=START + timedelta(days=29), st=status)
    ev = [{"text": "baseline", "value": 9.0, "ref": None, "added_at": _t(5).isoformat()},
          {"text": "week 2", "value": 15.0, "ref": "work_order:WO-1", "added_at": _t(11).isoformat()}]
    x("insert into pilot_criteria (id, tenant_id, plan_id, position, criterion, target, evidence) values "
      "(:id, :t, :p, 0, 'mttr_repeat_faults', 20, cast(:e as jsonb))",
      id=uuid.uuid4(), t=ids["tenant"], p=ids["plan"], e=json.dumps(ev))
    ids["incident"] = uuid.uuid4()
    x("insert into incident (id, tenant_id, machine_id, line_id, title, status, fault_code, started_at) "
      "values (:id, :t, :m, :l, 'Filler jam', 'open', 'F12', :s)",
      id=ids["incident"], t=ids["tenant"], m=ids["machine"], l=ids["line"], s=_t(9))
    x("insert into incident_event (id, tenant_id, incident_id, kind, text, ts, created_at) "
      "values (:id, :t, :i, 'ai_suggestion', 'Check the star wheel sensor', :ts, :ts)",
      id=uuid.uuid4(), t=ids["tenant"], i=ids["incident"], ts=_t(9, 11))
    x("insert into incident (id, tenant_id, machine_id, line_id, title, status, fault_code, started_at) "
      "values (:id, :t, :m, :l, 'Before the pilot', 'open', 'F12', :s)",
      id=uuid.uuid4(), t=ids["tenant"], m=ids["machine"], l=ids["line"], s=_t(-5))
    ids["answer"] = uuid.uuid4()
    x("insert into answer_record (id, tenant_id, feature, machine_id, line_id, question, answer_text, checks_version, "
      "question_key, answer_hash, period, created_at) values (:id, :t, 'troubleshoot', :m, :l, 'Why F12?', "
      "'Star wheel sensor', 'v1', :k, :h, :per, :c)",
      id=ids["answer"], t=ids["tenant"], m=ids["machine"], l=ids["line"], k="a" * 64, h="b" * 64,
      per=START + timedelta(days=7), c=_t(10))
    x("insert into answer_feedback (id, tenant_id, answer_id, verdict, created_by, updated_at) values "
      "(:id, :t, :a, 'right', :u, :ts), (:id2, :t, :a, 'wrong', :u2, :ts2)",
      id=uuid.uuid4(), id2=uuid.uuid4(), t=ids["tenant"], a=ids["answer"], u=ids["user"], u2=ids["user2"],
      ts=_t(10, 12), ts2=_t(10, 13))
    return ids


def test_reads_live_pilots_and_their_records(engine):
    from store import service_session

    from api.routes.pilot_week import SqlSource

    src = SqlSource()
    with engine.begin() as conn:                     # seeding as the owner; reading as the route does
        a = _seed(conn)
        other = _seed(conn, status="proposed")
    with service_session(engine) as s:
        live = {p.plan_id: p for p in src.live_pilots(s, after=None, limit=200)}
        assert a["plan"] in live and other["plan"] not in live
        p = live[a["plan"]]
        assert (p.tenant, p.plant, p.line, p.start) == ("Synthetic Foods", "Plant North", "Filler line 3", START)
        assert src.live_pilot(s, other["plan"]) is None

        (c,) = src.criteria(s, p)
        assert c.key == "mttr_repeat_faults" and c.target == 20 and [e.value for e in c.evidence] == [9.0, 15.0]
        assert c.confirmed_met is None

        stops = src.stops(s, p, since=START - timedelta(days=30), until=START + timedelta(days=11))
        assert len(stops) == 2
        pilot_stop = [x for x in stops if x.id == str(a["incident"])][0]
        assert pilot_stop.ai_events == 1 and pilot_stop.end is None and pilot_stop.machine == str(a["machine"])
        assert src.stops(s, p, since=START, until=START + timedelta(days=11))[0].id == str(a["incident"])

        (ans,) = src.answers(s, p, since=START, until=START + timedelta(days=11))
        assert ans.id == str(a["answer"]) and ans.verdict == "wrong"       # the latest verdict wins
