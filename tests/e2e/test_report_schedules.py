"""E2E (brief 244): reports that send themselves. Real Postgres (STORE_TEST_DATABASE_URL; skips otherwise), the real
migrations, routes, RLS and worker job. Synthetic data, fake SMTP, no network, no LLM.

Story: two line leads each own a line; a third line belongs to someone else. An admin sets a default for production. The
worker subscribes the leads, sends each their pack on Monday 07:00 as an emailed PDF (once, however many ticks run), each pack
holds only that lead's line, its numbers equal the My lines page, the pause link stops it, a dead mail server is logged and a
retry delivers it. The other three packs are built from real rows.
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
MONDAY = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
SECRET = "e2e-signing-key"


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
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    with eng.begin() as conn:
        conn.execute(text("alter table auth.users add column if not exists email text"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def world(engine):
    import store
    from store import org

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "admin", "lead1", "lead2", "lead3", "plant", "line1", "line2", "line3", "m1", "m2", "m3")}
    t = ids["tenant"]
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        x("insert into tenant (id, name) values (:t, 'T')", t=t)
        for k, role in (("admin", "owner"), ("lead1", "member"), ("lead2", "member"), ("lead3", "member")):
            x("insert into auth.users (id, email) values (:u, :e)", u=ids[k], e=f"{k}@sample.example")
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=t, u=ids[k], r=role)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Akron')", p=ids["plant"], t=t)
        for i, name in ((1, "Filler"), (2, "Packaging"), (3, "Extruder")):
            x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, :n)", l=ids[f"line{i}"], t=t, p=ids["plant"], n=name)
            x("insert into machine (id, tenant_id, line_id, name) values (:m, :t, :l, :n)", m=ids[f"m{i}"], t=t, l=ids[f"line{i}"], n=f"Machine {i}")
            for j, (days_ago, minutes) in enumerate([(1, 60), (2, 45), (4, 30)]):
                start = MONDAY - timedelta(days=days_ago, hours=3)
                x("insert into downtime_event (tenant_id, machine_id, line_id, natural_key, started_at, ended_at, reason_text) "
                  "values (:t, :m, :l, :k, :a, :b, :r)", t=t, m=ids[f"m{i}"], l=ids[f"line{i}"], k=f"{i}-{j}", a=start,
                  b=start + timedelta(minutes=minutes), r="Jam" if j else None)
        x("insert into project (id, tenant_id, line_id, title, kind, owner_name, owner_id, status, due_date) values "
          "(:i, :t, :l, 'Filler fix', 'improvement', 'L', :o, 'in_progress', :d)", i=new(), t=t, l=ids["line1"], o=ids["lead1"],
          d=(MONDAY - timedelta(days=5)).date())
        x("insert into pilot_baseline_lock (line_id, tenant_id, window_start, window_end, stops, downtime_minutes) values "
          "(:l, :t, :a, :b, 3, 135)", l=ids["line1"], t=t, a=(MONDAY - timedelta(days=20)).date(), b=(MONDAY - timedelta(days=6)).date())
        x("insert into notification_channel (tenant_id, channel, enabled, config, tested_at) values (:t, 'email', true, "
          "cast(:c as jsonb), now())", t=t, c='{"host": "smtp.example", "sender": "racklore@example.com", "starttls": false}')
    with store.tenant_session(engine, t, ids["admin"]) as s:
        boss = org.create_position(s, title="Plant manager", level="director", department="plant_leadership", user_id=ids["admin"], name="Pat")
        for k, line in (("lead1", "line1"), ("lead2", "line2"), ("lead3", "line3")):
            seat = org.create_position(s, title="Line lead", level="lead", department="production", user_id=ids[k], name=k)
            org.set_ownership(s, seat, [("line", ids[line])])
    return ids


def _client(monkeypatch, engine, ids):
    from v3_harness import make_client, principal

    from api.routes import my_lines
    from api.routes import report_schedules as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    monkeypatch.setenv("NOTIFY_SIGNING_KEY", SECRET)
    client, who = make_client(routes.router, routes.public_router, my_lines.router)
    client.app.dependency_overrides[routes.get_now] = lambda: MONDAY
    client.app.dependency_overrides[my_lines.get_now] = lambda: MONDAY

    def as_(name):
        who.current = principal(tenant=ids["tenant"], user=ids[name])
        return client

    return as_, client


def _tick(engine, at, sinks):
    from worker import jobs_report_schedules as job

    return job.tick_all(engine, at=at, sink_factory=lambda c, cfg: sinks(c, cfg))


def test_reports_send_themselves_end_to_end(engine, world, monkeypatch):
    from reports import packs
    from store import report_schedules as rs
    from worker.schedules import MemorySinks

    ids, t = world, world["tenant"]
    monkeypatch.setenv("NOTIFY_SIGNING_KEY", SECRET)
    monkeypatch.setenv("APP_URL", "https://app.example")
    as_, client = _client(monkeypatch, engine, ids)

    # an admin sets a default for production; a lead cannot
    body = {"role_key": "production", "pack_key": "line_owner_weekly", "channel": "email", "weekday": 0, "time": "07:00", "tz": "UTC"}
    assert as_("lead1").put("/report-schedules/defaults", json=body).status_code == 403
    assert as_("admin").put("/report-schedules/defaults", json=body).status_code == 200

    # the worker subscribes the production leads, then sends on Monday 07:00; the other leads' packs hold only their line
    sinks = MemorySinks()
    stats = _tick(engine, MONDAY, sinks)
    assert stats.get("defaults") == 3 and stats.get("sent") == 3 and not stats.get("tenant_errors"), stats
    mail = {m.to: m for m in sinks.by_channel["email"].sent}
    assert set(mail) == {"lead1@sample.example", "lead2@sample.example", "lead3@sample.example"}
    one = mail["lead1@sample.example"]
    assert "Filler" in one.text and "Packaging" not in one.text and "Extruder" not in one.text
    assert one.attachment[1].startswith(b"%PDF") and one.subject == "Line owner weekly: Dec 14 to Dec 20"
    assert "Packaging" in mail["lead2@sample.example"].text and "Filler" not in mail["lead2@sample.example"].text

    # a repeated tick and a late one send nothing more
    assert _tick(engine, MONDAY.replace(minute=5), sinks).get("sent", 0) == 0
    assert _tick(engine, MONDAY.replace(hour=10), sinks).get("sent", 0) == 0
    assert len(sinks.by_channel["email"].sent) == 3

    # the pack holds the numbers the My lines page holds, and names nothing the lead cannot open
    page = as_("lead1").get("/my-lines").json()["lines"][0]
    pack = as_("lead1").get("/report-schedules/preview?pack=line_owner_weekly").json()
    row = pack["sections"][0]["rows"][0]
    oee, down = row["cells"]
    assert row["label"] == page["name"] == "Filler"
    assert down["value"] == page["downtime"]["week"] and down.get("normal") == page["downtime"]["week_normal"]
    assert oee["value"] == page["oee"]["value"] and oee["goal"] == page["oee"]["goal"]
    assert pack["sections"][2]["rows"][0]["cells"][0]["value"] == page["stops_waiting"]
    assert pack["sections"][3]["rows"][0]["label"] == "Filler fix"
    lines, people = packs.pack_ids(pack)
    assert lines == {ids["line1"]} and people <= {ids["lead1"]}
    assert as_("admin").get("/report-schedules/preview?pack=line_owner_weekly").json()["sections"][0]["rows"] == []   # admin owns none
    pdf = as_("lead1").get("/report-schedules/preview?pack=line_owner_weekly&format=pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # the send log: what was sent, to whom, and that it was delivered
    log = as_("lead1").get("/report-schedules/sends").json()["sends"]
    assert [(x["status"], x["channel"], x["period_key"]) for x in log] == [("sent", "email", "2026-W52")]
    assert len(as_("admin").get("/report-schedules/sends?everyone=true").json()["sends"]) == 3
    assert len(as_("lead2").get("/report-schedules/sends").json()["sends"]) == 1

    # the pause link in the email works without logging in, and only for that subscription
    token = one.text.split("Pause these reports: ")[1].split("token=")[1].split()[0]
    check = client.get(f"/public/report-schedules/link?token={token}")
    assert check.status_code == 200 and check.json()["action"] == "pause" and check.json()["done"] is False
    assert client.post("/public/report-schedules/link", json={"token": token}).json()["done"] is True
    assert client.get("/public/report-schedules/link?token=nonsense").status_code == 404
    _r = as_("lead1").get("/report-schedules"); assert _r.status_code == 200, _r.text
    subs = {s["id"]: s for s in _r.json()["subscriptions"]}
    assert [s["status"] for s in subs.values()] == ["paused"]
    assert [s["status"] for s in as_("lead2").get("/report-schedules").json()["subscriptions"]] == ["active"]
    next_monday = MONDAY + timedelta(days=7)
    sinks2 = MemorySinks()
    assert _tick(engine, next_monday, sinks2).get("sent") == 2 and "lead1@sample.example" not in {m.to for m in sinks2.by_channel["email"].sent}
    assert len(as_("lead1").get("/report-schedules/sends").json()["sends"]) == 1            # nothing new for the paused person

    # a dead mail server is logged on the row; a retry delivers it
    down = MemorySinks(fail={"email": "SMTP: SMTPServerDisconnected"})
    two_weeks = MONDAY + timedelta(days=14)
    assert _tick(engine, two_weeks, down).get("failed") == 2
    failed = [x for x in as_("lead2").get("/report-schedules/sends").json()["sends"] if x["status"] == "failed"]
    assert len(failed) == 1 and failed[0]["error"] == "SMTP: SMTPServerDisconnected" and failed[0]["attempts"] == 2
    assert as_("lead3").post(f"/report-schedules/sends/{failed[0]['id']}/retry").status_code == 404      # not theirs
    assert as_("lead2").post(f"/report-schedules/sends/{failed[0]['id']}/retry").json()["status"] == "pending"
    ok = MemorySinks()
    assert _tick(engine, two_weeks.replace(minute=10), ok).get("sent") == 1
    assert [x["status"] for x in as_("lead2").get("/report-schedules/sends").json()["sends"]] == ["sent", "sent", "sent"]

    # RLS, not only the routes: another tenant's session sees none of it
    import store

    other = uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("insert into tenant (id, name) values (:t, 'Other')"), {"t": other})
        c.execute(text("insert into auth.users (id) values (:u)"), {"u": other})
        c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": other, "u": other})
    with store.tenant_session(engine, other, other) as s:
        assert rs.list_sends(s, everyone=True) == [] and rs.list_defaults(s) == []


def test_the_other_three_packs_build_from_real_rows(engine, world, monkeypatch):
    from reports import packs

    ids = world
    as_, _ = _client(monkeypatch, engine, ids)
    for key in ("department_weekly", "plant_monthly", "pilot_weekly"):
        r = as_("admin").get(f"/report-schedules/preview?pack={key}")
        assert r.status_code == 200, (key, r.text)
        pack = r.json()
        assert pack["key"] == key and pack["sections"] and pack["footer"] == packs.PACK_FOOTER
        assert as_("admin").get(f"/report-schedules/preview?pack={key}&format=pdf").status_code == 200
    plant = as_("admin").get("/report-schedules/preview?pack=plant_monthly").json()
    assert plant["period"]["label"] == "November 2026"
    assert [r["label"] for r in plant["sections"][1]["rows"]][:2] == ["Plant leadership", "Production"]
    assert plant["sections"][2]["cells"][0]["display"] == "No data yet"                       # no downtime cost set: said, not zero
    pilot = as_("admin").get("/report-schedules/preview?pack=pilot_weekly").json()
    heads = [r for r in pilot["sections"][0]["rows"] if r["label"] in ("Filler", "Packaging", "Extruder")]
    assert [r["label"] for r in heads] == ["Filler"]                                           # only lines that have a pilot
    assert heads[0]["cells"][0]["label"] == "Checklist passed" and heads[0]["cells"][1]["value"] == 6
    assert any("At least 14 days of stops" in r["label"] for r in pilot["sections"][0]["rows"])
    dept = as_("lead1").get("/report-schedules/preview?pack=department_weekly").json()
    assert dept["recipient"]["department"] == "Production"
    assert [x["label"] for x in dept["sections"][2]["rows"]] == ["Filler fix"]                  # production's lines only
    assert [c["label"] for c in dept["sections"][1]["cells"]] == ["Opened", "Closed", "Open now", "Past their due date"]


def test_a_person_without_a_department_cannot_subscribe_to_the_department_pack(engine, world, monkeypatch):
    ids = world
    outsider = str(uuid.uuid4())
    with engine.begin() as c:
        c.execute(text("insert into auth.users (id, email) values (:u, 'out@sample.example')"), {"u": outsider})
        c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"), {"t": ids["tenant"], "u": outsider})
    ids = {**ids, "outsider": outsider}
    as_, _ = _client(monkeypatch, engine, ids)
    mine = {p["key"]: p for p in as_("outsider").get("/report-schedules").json()["packs"]}
    assert mine["department_weekly"]["allowed"] is False
    assert as_("outsider").put("/report-schedules/subscriptions", json={"pack_key": "department_weekly"}).status_code == 403
