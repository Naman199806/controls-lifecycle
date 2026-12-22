"""E2E (brief 218): a round template is approved in the line book, scheduled for a team, done from the phone's outbox;
abnormal findings become one routed ticket each, compliance counts it, and a trend is linked. Real Postgres with
row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module). A second tenant sees none of it.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82')  # a real 2x2 picture: a broken one is refused
PHOTO = "floor-photo-" + "c" * 32 + ".png"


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
        if raw.execute("select to_regclass('public.round_run')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0218_operator_rounds.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


class Docs:
    def __init__(self):
        self.files: dict[tuple[str, str], bytes] = {}

    def put(self, ref, tenant, data):
        self.files[(tenant, ref)] = data

    def get(self, ref, tenant):
        return self.files[(tenant, ref)]


def test_round_from_approval_to_ticket_and_compliance_on_postgres(engine, monkeypatch):
    from store import line_book, routing, tenant_session
    from v3_harness import make_client, principal

    from api.routes import rounds as routes

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("ta", "tb", "ua", "ux", "ub", "plant", "line", "m1")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for t, users in (("ta", ("ua", "ux")), ("tb", ("ub",))):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[t], n=f"E2E rounds {t}")
            for u in users:
                x("insert into auth.users (id) values (:u)", u=ids[u])
                x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=ids[t], u=ids[u])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Plant')", p=ids["plant"], t=ids["ta"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Line 1')", l=ids["line"], t=ids["ta"], p=ids["plant"])
        x("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, 'Press', 3)",
          m=ids["m1"], t=ids["ta"], l=ids["line"])

    docs = Docs()
    docs.put(PHOTO, ids["ta"], PNG)
    monkeypatch.setattr(routes, "tenant_db", lambda p: tenant_session(engine, p.tenant_id, p.user_id))
    monkeypatch.setattr(routes, "_docs", lambda: docs)

    # the template: proposed by one person, approved by another, only then does it exist
    author, approver = (uuid.UUID(ids["ua"]), "Ana"), (uuid.UUID(ids["ux"]), "Xavi")
    cols = [{"key": k, "label": k} for k in ("check", "machine", "type", "unit", "min", "max")]
    body = {"columns": cols, "rows": [
        {"id": "belt", "cells": {"check": "Belt not frayed", "machine": "press"}},
        {"id": "air", "cells": {"check": "Air pressure", "machine": "Press", "type": "reading", "unit": "bar", "min": "5", "max": "7"}},
    ]}
    with tenant_session(engine, ids["ta"], ids["ua"]) as s:
        routing.config(s, uuid.UUID(ids["plant"]))
        page = line_book.ensure_page(s, author, line_id=uuid.UUID(ids["line"]))
        sec = line_book.add_section(s, page, "rounds", "Press morning round", author)
        change = line_book.create_change(s, sec["id"], author, content=body, reason="Daily care", submit=True)
    a, who = make_client(routes.router)
    mine = principal(tenant=ids["ta"], user=ids["ua"])
    who.current = mine
    assert a.get(f"/plants/{ids['plant']}/rounds").json()["rounds"] == []
    with tenant_session(engine, ids["ta"], ids["ux"]) as s:
        for team in line_book.get_change(s, change["id"])["teams"]:
            line_book.decide(s, change["id"], team["team_id"], "approve", approver)

    listed = a.get(f"/plants/{ids['plant']}/rounds").json()
    (rnd,) = listed["rounds"]
    assert rnd["version"] == 1 and rnd["machine_ids"] == [ids["m1"]] and rnd["periods"] == []
    team = next(t for t in listed["teams"] if t["name"] == "Maintenance")
    sid = rnd["section_id"]
    assert a.put(f"/rounds/{sid}/schedule", json={"frequency": "daily", "team_id": team["id"], "tz": "Mars/Base"}).status_code == 422
    assert a.put(f"/rounds/{sid}/schedule", json={"frequency": "daily", "team_id": team["id"], "tz": "UTC"}).status_code == 200
    (period,) = a.get(f"/plants/{ids['plant']}/rounds").json()["rounds"][0]["periods"][:1]

    now = datetime.now(timezone.utc).replace(microsecond=0)

    def run(client_id, answers):
        return {"client_id": client_id, "section_id": sid, "version": 1, "your_name": "Ana", "scanned": True,
                "started_at": (now - timedelta(minutes=5)).isoformat(), "finished_at": now.isoformat(),
                "period_start": period["start"], "answers": answers}

    bad = {"belt": {"result": "not_ok", "photo_ref": PHOTO}, "air": {"value": 8.2, "note": "regulator drifting"}}
    first = a.post("/rounds/sync", json={"items": [
        run("phone-item-0001", bad),
        run("phone-item-0002", {"belt": {"result": "ok"}, "air": {"value": 9}}),      # abnormal with no note: refused
    ]})
    assert first.status_code == 200, first.text
    saved, refused = first.json()["results"]
    assert saved["status"] == "saved" and [t["created"] for t in saved["tickets"]] == [True, True]
    assert refused["status"] == "rejected" and "note or a photo" in refused["error"]
    assert a.post("/rounds/sync", json={"items": [run("phone-item-0001", bad)]}).json()["results"][0]["status"] == "duplicate"

    with engine.connect() as c:
        tickets = c.execute(text("select title, team_id, machine_id, source->>'kind' as kind from ticket order by number")).all()
        assert [t.title for t in tickets] == ["Press: Belt not frayed (Not OK)", "Press: Air pressure (8.2 bar)"]
        assert all(t.team_id is not None and str(t.machine_id) == ids["m1"] and t.kind == "round" for t in tickets)
        assert c.execute(text("select count(*) from ticket_attachment")).scalar() == 1

    again = a.post("/rounds/sync", json={"items": [run("phone-item-0003", bad)]}).json()["results"][0]
    assert [t["created"] for t in again["tickets"]] == [False, False]      # the open ticket gets a comment instead

    comp = a.get(f"/plants/{ids['plant']}/rounds/compliance").json()
    assert comp["rounds"][0]["totals"] == {"done": 1, "late": 0, "skipped": 0, "open": 0, "on_time_pct": 100}
    assert comp["teams"][0]["team_name"] == "Maintenance"
    trend = comp["trends"][0]
    assert trend["count"] == 2 and trend["machine_name"] == "Press" and sum(trend["weeks"]) == 2
    link = {"section_id": sid, "checkpoint_id": trend["checkpoint_id"], "machine_id": trend["machine_id"],
            "ticket_id": trend["ticket_id"]}
    assert a.post("/rounds/trends/link", json=link).status_code == 204
    linked = a.get(f"/plants/{ids['plant']}/rounds/compliance").json()["trends"]
    assert any(x["links"] for x in linked)

    assert a.get(f"/rounds/photos/{PHOTO}").status_code == 200
    b, who.current = a, principal(tenant=ids["tb"], user=ids["ub"])
    assert b.get(f"/plants/{ids['plant']}/rounds").status_code == 404
    assert b.get(f"/rounds/photos/{PHOTO}").status_code == 404
    assert b.post("/rounds/sync", json={"items": [run("phone-item-0009", bad)]}).json()["results"][0]["status"] == "rejected"
    assert b.post("/rounds/trends/link", json=link).status_code == 404
