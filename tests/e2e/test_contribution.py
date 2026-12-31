"""E2E (brief 229): the contribution record on real Postgres with row-level security, over the real org, goals,
projects, tickets, department requests, fixes and skills matrix.

Off until an admin turns it on; every number traces to a row; the person reads the same page as their manager; a peer
gets 404; views and exports are in the audit log; people are never ordered by a number. Read-only toward plant systems.
Skips without STORE_TEST_DATABASE_URL (one fresh database per module).
"""
from __future__ import annotations

import io
import json
import os
import sys
import uuid
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)
OCT, NOV = datetime(2026, 10, 20, 9, tzinfo=UTC), date(2026, 11, 2)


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
        if raw.execute("select to_regclass('public.contribution_setting')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0229_contribution.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    with eng.begin() as conn:                    # Supabase's auth.users has it; the local shim does not
        conn.execute(text("alter table auth.users add column if not exists email text"))
    yield eng
    eng.dispose()


def _seed(engine, ids):
    new = lambda: str(uuid.uuid4())  # noqa: E731
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        t, me = ids["tenant"], ids["tech"]
        x("insert into tenant (id, name) values (:t, 'T')", t=t)
        for k, role in (("boss", "owner"), ("mgr", "member"), ("peer", "member"), ("tech", "member")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=t, u=ids[k], r=role)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Akron')", p=ids["plant"], t=t)
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Filler')", l=ids["line"], t=t,
          p=ids["plant"])
        seats = {}
        for k, name, boss in (("boss", "Bo Boss", None), ("mgr", "Morgan Manager", "boss"),
                              ("peer", "Pat Peer", "boss"), ("tech", "Tess Tech", "mgr")):
            seats[k] = new()
            x("insert into org_person (tenant_id, id, name, joined) values (:t, :i, :n, true)", t=t, i=ids[k], n=name)
            x("insert into org_position (id, tenant_id, person_id, title, plant_id, level, reports_to_position_id) "
              "values (:i, :t, :u, :title, :p, 'individual', :r)", i=seats[k], t=t, u=ids[k], title=f"{name} seat",
              p=ids["plant"], r=seats.get(boss))
        x("insert into org_ownership (tenant_id, position_id, kind, target_id) values (:t, :p, 'line', :l)", t=t,
          p=seats["tech"], l=ids["line"])

        result = {"downtime": {"status": "ok", "recovered_minutes_per_month": 240, "dollars_per_month": 800,
                               "cost": {"basis": "plant"}, "repeat_stops_before": 3, "repeat_stops_after": 0}}
        x("insert into project (id, tenant_id, line_id, title, kind, owner_name, owner_id, status, completed_on, result) "
          "values (:i, :t, :l, 'Capper fix', 'improvement', 'Tess', :o, 'done', :d, cast(:r as jsonb))",
          i=ids["project"], t=t, l=ids["line"], o=me, d=NOV, r=json.dumps(result))

        def ticket(key, number, title, kind="work_order", *, restricted=False, labels="{}", due=None):
            x("insert into ticket (id, tenant_id, plant_id, number, title, kind, status, close_reason, owner_id, "
              "owner_name, line_id, restricted, labels, due_on, created_by_name, created_at, updated_at) "
              "values (:i, :t, :p, :n, "
              ":title, :k, 'done', 'fixed', :o, 'Tess', :l, :r, cast(:lb as text[]), :d, 'Tess', :at, :at)", i=ids[key],
              t=t, p=ids["plant"], n=number, title=title, k=kind, o=me, l=ids["line"], r=restricted, lb=labels,
              d=due, at=OCT)
            x("insert into ticket_event (id, tenant_id, ticket_id, kind, text, by_name, at) values "
              "(:i, :t, :k, 'status', 'Status: To do to Done', 'Tess', :at)", i=new(), t=t, k=ids[key], at=OCT)

        ticket("pm", 1001, "Monthly PM", labels="{PM}", due=date(2026, 10, 25))
        ticket("secret", 1002, "Restricted job", restricted=True)
        ticket("idea", 1003, "Guard idea", "improvement")
        ticket("ppap", 1004, "PPAP sample", "follow_up")
        # edited after the quarter ended: it still belongs to the day it was finished
        x("update ticket set updated_at = '2027-02-03' where id = :i", i=ids["ppap"])
        for key, kind, dept, details, project in (
                ("idea", "ci_idea", "continuous_improvement", {}, ids["project"]),
                ("ppap", "ppap_item", "npi", {"status": "approved"}, None)):
            x("insert into department_work (ticket_id, tenant_id, plant_id, kind_key, department_key, details, "
              "sla_due_at, project_id, author_id, author_name, created_at) values (:k, :t, :p, :kind, :dept, "
              "cast(:d as jsonb), :at, :pr, :u, 'Tess', :at)", k=ids[key], t=t, p=ids["plant"], kind=kind, dept=dept,
              d=json.dumps(details), pr=project, u=me, at=OCT)
        x("insert into moc_request (id, tenant_id, line_id, ref, machine_ids, kind, title, reason, rollback_plan, "
          "status, requested_by, requester_name, submitted_at, created_at) values (:i, :t, :l, 'MOC-0001', "
          "cast(:m as uuid[]), 'plc', 'Retune capper', 'jams', 'restore', 'review', :u, 'Tess', :at, :at)", i=new(),
          t=t, l=ids["line"], m="{" + new() + "}", u=me, at=OCT)
        incident = new()
        x("insert into incident (id, tenant_id, line_id, title, started_at) values (:i, :t, :l, 'Capper jam', :at)",
          i=incident, t=t, l=ids["line"], at=OCT)
        x("insert into job_summary (id, tenant_id, incident_id, line_id, status, origin, draft_text, text, "
          "confirmed_by, confirmed_by_name, confirmed_at) values (:i, :t, :inc, :l, 'confirmed', 'rules', 'd', 'd', "
          ":u, 'Tess', :at)", i=new(), t=t, inc=incident, l=ids["line"], u=me, at=OCT)
        person, skill = new(), new()
        x("insert into skill_person (id, tenant_id, line_id, name, shift, user_id) values (:i, :t, :l, 'Tess', 'day', "
          ":u)", i=person, t=t, l=ids["line"], u=me)
        x("insert into skill (id, tenant_id, line_id, key, name, kind) values (:i, :t, :l, 'capper', 'Capper', "
          "'machine')", i=skill, t=t, l=ids["line"])
        x("insert into person_skill (id, tenant_id, person_id, skill_id, level, confirmed_by) values "
          "(:i, :t, :p, :s, 3, :u)", i=new(), t=t, p=person, s=skill, u=ids["mgr"])
        period, goal = new(), new()
        x("insert into goal_period (id, tenant_id, name, starts_on, ends_on) values (:i, :t, '2026-Q4', "
          "'2026-10-01', '2026-12-31')", i=period, t=t)
        x("insert into goal (id, tenant_id, owner_kind, owner_id, target, baseline, due, status, title, direction, "
          "period_id, person_id, person_name, agreement, proposed_by, start_on) values (:i, :t, 'person', :u, 40, 60, "
          "'2026-11-30', 'on_track', 'Cut MTTR', 'down', :p, :u, 'Tess', 'accepted', :u, '2026-10-05')", i=goal, t=t,
          u=me, p=period)
        x("insert into goal_checkin (id, tenant_id, goal_id, period_start, health, note, value, author_id, "
          "author_name) values (:i, :t, :g, '2026-11-23', 'on_track', 'there', 38, :u, 'Tess')", i=new(), t=t, g=goal,
          u=me)


def test_contribution_end_to_end(engine, monkeypatch):
    import store
    from v3_harness import make_client, principal

    from api.routes import contribution as routes

    ids = {k: str(uuid.uuid4()) for k in ("tenant", "boss", "mgr", "peer", "tech", "plant", "line", "project", "pm",
                                          "secret", "idea", "ppap")}
    _seed(engine, ids)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    client, who = make_client(routes.router)

    def as_(name):
        who.current = principal(tenant=ids["tenant"], user=ids[name])
        return client

    record = f"/contribution/people/{ids['tech']}?period=2026-Q4"
    off = as_("tech").get(record)
    assert off.status_code == 403 and off.json()["error"]["code"] == "CONTRIBUTION_OFF"
    assert as_("mgr").put("/contribution/settings", json={"mode": "chain"}).status_code == 403
    assert as_("boss").put("/contribution/settings", json={"mode": "chain"}).status_code == 200

    got = as_("mgr").get(record)
    assert got.status_code == 200, got.text
    numbers = {m["key"]: m for m in got.json()["metrics"]}
    assert numbers["verified_minutes"]["value"] == 240 and numbers["verified_savings"]["value"] == 800
    assert numbers["repeat_faults_eliminated"]["value"] == 1
    assert numbers["ideas_to_projects"]["value"] == 1 and numbers["fixes_captured"]["value"] == 1
    assert numbers["goals_met"]["value"] == 1 and numbers["checkins_kept"]["value"] == 1
    assert numbers["pm_on_time"]["display"] == "1 of 1"
    assert numbers["tickets_work_order"]["value"] == 1                       # the restricted ticket is not counted
    assert numbers["eng_changes"]["value"] == 1 and numbers["ppap_items"]["value"] == 1
    assert numbers["skills_signed_off"]["value"] == 1 and numbers["only_cover"]["value"] == 1
    assert got.json()["context"]["workload"]["lines_owned"] == 1
    assert "Restricted job" not in got.text

    mine = as_("tech").get(record).json()                                    # the same page, restricted rows and all
    theirs = got.json()
    mine.pop("may"), theirs.pop("may")
    assert mine == theirs
    assert as_("peer").get(record).status_code == 404
    assert as_("boss").get(record).status_code == 200

    for name, note in (("tech", "Ask me about PMs"), ("mgr", "Solid capper work")):
        saved = as_(name).put(f"/contribution/people/{ids['tech']}/note", json={"period": "2026-Q4", "text": note})
        assert saved.status_code == 204, saved.text
    assert as_("tech").get(record).json()["notes"]["manager"]["text"] == "Solid capper work"

    pdf = as_("mgr").get(f"/contribution/people/{ids['tech']}/one-pager.pdf?period=2026-Q4")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    team = as_("boss").get("/contribution/team?scope=all").json()
    assert [p["name"] for p in team["people"]] == ["Morgan Manager", "Pat Peer", "Tess Tech"]
    files = as_("boss").get("/contribution/team/one-pagers?scope=all&period=2026-Q4&format=zip")
    assert len(zipfile.ZipFile(io.BytesIO(files.content)).namelist()) == 3
    assert as_("boss").get("/contribution/team?sort=verified_minutes").status_code == 400

    seen = as_("tech").get(f"/contribution/people/{ids['tech']}/access").json()["items"]
    assert {(a["who"], a["action"]) for a in seen} >= {("Morgan Manager", "viewed_record"),
                                                       ("Morgan Manager", "exported"), ("Bo Boss", "exported")}
    with store.tenant_session(engine, ids["tenant"], ids["mgr"]) as s:       # RLS: a member cannot flip the switch
        assert s.conn.execute(text("update contribution_setting set mode = 'off'")).rowcount == 0
