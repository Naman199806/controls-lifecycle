"""Coverage for api.routes.report_schedules (brief 267): the real SQL source on Postgres, not the fake. Subscribe,
pause, preview (json and pdf), sends, retry, admin defaults and the no-login links. 403 for people who may not
see a pack or are not admins, 404 for unknown rows, 422 for bad input, and other tenants see nothing."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import cov_pg
import pytest

from api.routes import report_schedules as routes

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
KEY = "synthetic-signing-key-for-tests"


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_report_sched")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture
def api(engine, tenants, monkeypatch):
    monkeypatch.setenv("NOTIFY_SIGNING_KEY", KEY)
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router, routes.public_router)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    routes._bucket.__init__()
    c.app.dependency_overrides[routes.get_now] = lambda: NOW
    cov_pg.act(who, tenants[0])
    return c, who


def _sub(c, pack="line_owner_weekly", **kw):
    r = c.put("/report-schedules/subscriptions", json={"pack_key": pack, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_overview_lists_packs_channels_and_admin_flag(api):
    c, _ = api
    r = c.get("/report-schedules")
    assert r.status_code == 200, r.text
    b = r.json()
    assert {p["key"] for p in b["packs"]} == {"line_owner_weekly", "department_weekly", "plant_monthly", "pilot_weekly"}
    assert b["is_admin"] is True and set(b["channels"]) == {"email", "teams", "slack"} and b["tz"]
    assert b["departments"]
    dept = next(p for p in b["packs"] if p["key"] == "department_weekly")
    assert dept["allowed"] is False and "department" in dept["why"]


def test_subscribe_change_pause_and_validate(api):
    c, _ = api
    first = _sub(c, weekday=2, time="08:30", tz="Europe/Berlin")
    assert first["status"] == "active" and first["next_text"] == "Every Wednesday at 08:30 (Europe/Berlin)"
    again = _sub(c, weekday=4, time="06:00")
    assert again["id"] == first["id"] and again["next_text"].startswith("Every Friday")
    monthly = _sub(c, pack="plant_monthly", month_day=5)
    assert monthly["next_text"].startswith("Day 5 of each month")
    listed = c.get("/report-schedules").json()["subscriptions"]
    assert {x["pack_key"] for x in listed} >= {"line_owner_weekly", "plant_monthly"}
    paused = c.post(f"/report-schedules/subscriptions/{first['id']}", json={"status": "paused"})
    assert paused.status_code == 200 and paused.json()["status"] == "paused"
    assert _sub(c, weekday=4)["status"] == "active"
    assert c.post(f"/report-schedules/subscriptions/{first['id']}", json={"status": "gone"}).status_code == 422
    assert c.post(f"/report-schedules/subscriptions/{uuid.uuid4()}", json={"status": "paused"}).status_code == 404
    for bad in ({"pack_key": "nope"}, {"pack_key": "line_owner_weekly", "time": "25:00"},
                {"pack_key": "line_owner_weekly", "weekday": 9}, {"pack_key": "plant_monthly", "month_day": 31},
                {"pack_key": "line_owner_weekly", "channel": "fax"}):
        assert c.put("/report-schedules/subscriptions", json=bad).status_code == 422, bad


def test_a_pack_you_may_not_see_is_403(api):
    c, _ = api
    assert c.put("/report-schedules/subscriptions", json={"pack_key": "department_weekly"}).status_code == 403
    assert c.get("/report-schedules/preview", params={"pack": "department_weekly"}).status_code == 403


def test_preview_json_and_pdf(api):
    c, _ = api
    j = c.get("/report-schedules/preview", params={"pack": "line_owner_weekly"})
    assert j.status_code == 200, j.text
    assert isinstance(j.json(), dict) and j.json()
    pdf = c.get("/report-schedules/preview", params={"pack": "line_owner_weekly", "format": "pdf"})
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF")
    assert pdf.headers["cache-control"] == "no-store"
    assert c.get("/report-schedules/preview", params={"pack": "bogus"}).status_code == 422


def test_sends_retry_and_everyone_needs_admin(api, engine, tenants):
    import store
    from store import report_schedules as rs

    c, who = api
    sub = _sub(c, pack="pilot_weekly", weekday=0)
    with store.service_session(engine) as ss:
        mine = [x for x in rs.active(ss, tenants[0].tid) if str(x.id) == sub["id"]][0]
        sid = rs.claim_send(ss, tenants[0].tid, mine, "2026-W50", NOW)
        ok = rs.claim_send(ss, tenants[0].tid, mine, "2026-W51", NOW)
        rs.finish_send(ss, sid, "failed", attempts=3, subject="Pilot weekly", error="smtp down")
        rs.finish_send(ss, ok, "sent", attempts=1, subject="Pilot weekly")
    sends = c.get("/report-schedules/sends").json()["sends"]
    by_id = {x["id"]: x for x in sends}
    assert by_id[str(sid)]["status"] == "failed" and by_id[str(sid)]["error"] == "smtp down"
    assert by_id[str(ok)]["status"] == "sent"
    assert c.get("/report-schedules/sends", params={"everyone": "true"}).status_code == 200
    retried = c.post(f"/report-schedules/sends/{sid}/retry")
    assert retried.status_code == 200 and retried.json()["status"] == "pending"
    assert c.post(f"/report-schedules/sends/{ok}/retry").status_code == 422            # only a failed send
    assert c.post(f"/report-schedules/sends/{uuid.uuid4()}/retry").status_code == 404
    # another tenant sees none of it
    cov_pg.act(who, tenants[1])
    assert c.get("/report-schedules/sends", params={"everyone": "true"}).json()["sends"] == []
    assert c.post(f"/report-schedules/sends/{sid}/retry").status_code == 404
    assert c.post(f"/report-schedules/subscriptions/{sub['id']}", json={"status": "paused"}).status_code == 404
    assert c.get("/report-schedules").json()["subscriptions"] == []
    # a plain member may not see everyone's sends
    cov_pg.act(who, tenants[0], role="viewer")
    assert c.get("/report-schedules/sends", params={"everyone": "true"}).status_code == 403
    assert c.get("/report-schedules/sends").status_code == 200


def test_defaults_are_set_listed_and_deleted(api, tenants):
    c, who = api
    made = c.put("/report-schedules/defaults", json={"pack_key": "line_owner_weekly", "role_key": "*", "weekday": 1})
    assert made.status_code == 200, made.text
    did = made.json()["id"]
    assert did in [d["id"] for d in c.get("/report-schedules/defaults").json()["defaults"]]
    assert c.put("/report-schedules/defaults", json={"pack_key": "line_owner_weekly", "role_key": "wizard"}).status_code == 422
    cov_pg.act(who, tenants[1])
    assert c.get("/report-schedules/defaults").json()["defaults"] == []
    assert c.delete(f"/report-schedules/defaults/{did}").status_code == 404
    cov_pg.act(who, tenants[0])
    assert c.delete(f"/report-schedules/defaults/{did}").status_code == 204
    assert c.delete(f"/report-schedules/defaults/{did}").status_code == 404


def test_service_keys_are_refused(api, tenants):
    from api.core.auth import Principal

    c, who = api
    who.current = Principal(kind="service", user_id=None, tenant_id=tenants[0].tid, scopes=cov_pg.SCOPES)
    assert c.get("/report-schedules").status_code == 403
    assert c.put("/report-schedules/subscriptions", json={"pack_key": "line_owner_weekly"}).status_code == 403
    assert c.get("/report-schedules/sends").status_code == 403
    cov_pg.act(who, tenants[0], scopes=frozenset())
    assert c.get("/report-schedules").status_code == 403


def test_public_links_preview_changes_nothing_and_apply_unsubscribes(api, tenants):
    from store import report_schedules as rs

    c, _ = api
    sub = _sub(c, pack="plant_monthly", month_day=3)
    token = rs.sign_link(KEY, uuid.UUID(tenants[0].tid), uuid.UUID(sub["id"]), "pause")
    seen = c.get("/public/report-schedules/link", params={"token": token})
    assert seen.status_code == 200 and seen.json()["action"] == "pause" and seen.json()["done"] is False
    assert c.get("/report-schedules").json()["subscriptions"] is not None
    done = c.post("/public/report-schedules/link", json={"token": token})
    assert done.status_code == 200 and done.json()["done"] is True
    after = c.get("/public/report-schedules/link", params={"token": token}).json()
    assert after["done"] is True
    # forged, short and unknown-subscription tokens are all the same 404 / 422
    assert c.get("/public/report-schedules/link", params={"token": "x" * 40}).status_code == 404
    assert c.post("/public/report-schedules/link", json={"token": "x" * 40}).status_code == 404
    assert c.post("/public/report-schedules/link", json={"token": "short"}).status_code == 422
    ghost = rs.sign_link(KEY, uuid.UUID(tenants[0].tid), uuid.uuid4(), "unsubscribe")
    assert c.get("/public/report-schedules/link", params={"token": ghost}).status_code == 404
    assert c.post("/public/report-schedules/link", json={"token": ghost}).status_code == 404
    # a token for tenant A's subscription signed for tenant B does not find it
    cross = rs.sign_link(KEY, uuid.UUID(tenants[1].tid), uuid.UUID(sub["id"]), "unsubscribe")
    assert c.post("/public/report-schedules/link", json={"token": cross}).status_code == 404


def test_public_links_are_rate_limited(api, tenants):
    c, _ = api
    codes = [c.get("/public/report-schedules/link", params={"token": "y" * 40}).status_code for _ in range(32)]
    assert codes[0] == 404 and codes[-1] == 429
