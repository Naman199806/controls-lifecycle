"""Management-of-change routes (brief 125). Validation and the register export run without a database; the
approval flow, permissions and RLS run on a real Postgres (all migrations) and skip without STORE_TEST_DATABASE_URL.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from sqlalchemy import text

from api.routes import moc as routes

REPO = Path(__file__).resolve().parents[3]
TODAY = date(2026, 12, 8)
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


# ---- without a database -----------------------------------------------------------------------------

def test_validation():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    lid, mid = uuid.uuid4(), uuid.uuid4()
    ok = {"kind": "plc", "title": "t", "reason": "r", "machine_ids": [str(mid)], "your_name": "Erin"}
    assert c.post(f"/lines/{lid}/moc", json={**ok, "kind": "wizardry"}).status_code == 422
    assert c.post(f"/lines/{lid}/moc", json={**ok, "machine_ids": []}).status_code == 422
    assert c.post(f"/lines/{lid}/moc", json={**ok, "title": ""}).status_code == 422
    assert c.post(f"/lines/{lid}/moc", json={k: v for k, v in ok.items() if k != "your_name"}).status_code == 422
    assert c.post(f"/moc/{uuid.uuid4()}/decisions", json={"decision": "merge"}).status_code == 422
    assert c.post(f"/moc/{uuid.uuid4()}/verify", json={"note": ""}).status_code == 422
    assert c.get(f"/lines/{lid}/moc", params={"status": "done"}).status_code == 422
    assert c.get(f"/lines/{lid}/moc/register", params={"format": "docx"}).status_code == 422
    assert c.put("/moc/controls-engineers", json={"engineers": [{"user_id": "nope", "display_name": "x"}]}
                 ).status_code == 422


def row(**kw):
    base = dict(ref="MOC-0001", kind="plc", title="Change jam timer", reason="Fewer jams", status="verified", safety=False,
                machine_names=["Capper 1"], requester_name="Erin", submitted_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                approvers=["Ben", "Olga"], approved_at=None, implemented_at=None, verified_at=None,
                rollback_plan="Restore the old L5X", max_rpn=160, links=1, retroactive_links=0)
    return N(**{**base, **kw})


def test_register_csv_lists_the_request_and_blocks_formula_injection():
    body = routes.register_csv([row(), row(ref="MOC-0002", title='=HYPERLINK("http://x","click")', reason="+1")]).decode("utf-8-sig")
    lines = body.strip().split("\r\n")
    assert lines[0].startswith("Ref,Kind,Title") and "Max RPN" in lines[0]
    assert "MOC-0001,plc,Change jam timer,Fewer jams,verified,no,Capper 1,Erin,2026-12-01T00:00:00+00:00,Ben; Olga" in lines[1]
    assert "'=HYPERLINK" in lines[2] and ",'+1," in lines[2]


def test_register_pdf_renders():
    pdf = routes.register_pdf([row(), row(ref="MOC-0002", title="A <b>tag</b> & more")], line_name="Line 3", today=TODAY)
    assert pdf.startswith(b"%PDF") and len(pdf) > 1500


def test_pending_slots_and_names_in_routing_out():
    from rules import moc_routing as mr
    from rules import review_routing as rr
    owner, backup = str(uuid.uuid4()), str(uuid.uuid4())
    r = mr.route_moc([rr.Steward(user_id=owner, role="owner", display_name="Olga"),
                      rr.Steward(user_id=backup, role="backup", display_name="Ben")], requester_id=str(uuid.uuid4()),
                     kind="procedure", title="t", reason="r", today=TODAY)
    out = routes.routing_out(r, mr.evaluate(r, [mr.Decision(user_id=owner, decision="approve")]),
                             {owner: "Olga", backup: "Ben"}, owner)
    assert out.approval == "approved" and out.slots[0].satisfied_by_name == "Olga" and out.can_decide


# ---- on a real database ------------------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.moc_request')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0055 existed
                files = [REPO / "db" / "migrations" / "0055_moc.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    out: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        ta = conn.execute(text("insert into tenant (name) values ('MOC Tenant A') returning id")).scalar_one()
        tb = conn.execute(text("insert into tenant (name) values ('MOC Tenant B') returning id")).scalar_one()
        for name, t, role in (("owner", ta, "owner"), ("backup", ta, "member"), ("eng", ta, "member"),
                              ("req", ta, "member"), ("other", tb, "owner")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t, "u": uid, "r": role})
            out[name] = (str(t), str(uid))
    return out


@pytest.fixture
def client(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_moc_today] = lambda: TODAY

    def as_(name: str, scopes=WRITE):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=scopes)
        return c
    return as_


def a_line(engine, tenant: str, user: str) -> tuple[str, str]:
    from store import lines, machines, plants, tenant_session
    with tenant_session(engine, tenant, user) as s:
        p = plants.create(s, f"MOC plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Capper line")
        m = machines.create(s, ln.id, "Capper 1")
    return str(ln.id), str(m.id)


def test_approval_permissions_and_rls(engine, client, people):
    as_ = client
    uid = {k: v[1] for k, v in people.items()}
    line_id, machine_id = a_line(engine, *people["owner"])
    c = as_("owner")
    from store import line_hub as hub, tenant_session
    with tenant_session(engine, *people["owner"]) as s:
        hub.set_stewards(s, uuid.UUID(line_id), [
            hub.StewardIn(user_id=uuid.UUID(uid["owner"]), role="owner", display_name="Olga Owner"),
            hub.StewardIn(user_id=uuid.UUID(uid["backup"]), role="backup", display_name="Ben Backup")])
    body = {"kind": "procedure", "title": "New changeover sheet", "reason": "New bottle format",
            "machine_ids": [machine_id], "rollback_plan": "Use the old sheet", "your_name": "Rita Requester",
            "submit": True}
    r = as_("req").post(f"/lines/{line_id}/moc", json=body)
    assert r.status_code == 201, r.text
    moc = r.json()
    assert moc["status"] == "review" and moc["routing"]["state"] == "routed" and moc["mine"] is True
    assert moc["routing"]["can_decide"] is False                        # the requester never approves their own

    assert as_("req").post(f"/moc/{moc['id']}/decisions", json={"decision": "approve"}).status_code == 403
    assert as_("eng").post(f"/moc/{moc['id']}/decisions", json={"decision": "approve"}).status_code == 403
    assert as_("backup").post(f"/moc/{moc['id']}/decisions", json={"decision": "approve"}).status_code == 403  # owner is present
    assert as_("owner").post(f"/moc/{moc['id']}/decisions", json={"decision": "reject"}).status_code == 422  # why?
    r = as_("eng").post(f"/moc/{moc['id']}/decisions", json={"decision": "comment", "comment": "Which shift?",
                                                            "your_name": "Erin Eng"})
    assert r.status_code == 200 and r.json()["status"] == "review"
    r = as_("owner").post(f"/moc/{moc['id']}/decisions", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "approved" and [a["decision"] for a in done["approvals"]] == ["comment", "approve"]
    assert done["approvals"][1]["approver_name"] == "Olga Owner"

    assert as_("owner").post(f"/moc/{moc['id']}/verify", json={"note": "fine"}).status_code == 409   # not implemented
    assert as_("req").post(f"/moc/{moc['id']}/implemented").json()["status"] == "implemented"
    assert as_("owner").post(f"/moc/{moc['id']}/verify", json={"note": "fine"}).status_code == 403   # only the requester
    v = as_("req").post(f"/moc/{moc['id']}/verify", json={"note": "Two shifts, no issues"})
    assert v.status_code == 200 and v.json()["status"] == "verified"

    # another company sees nothing
    assert as_("other").get(f"/moc/{moc['id']}").status_code == 404
    assert as_("other").get(f"/lines/{line_id}/moc").status_code == 404
    csv_ = as_("owner").get(f"/lines/{line_id}/moc/register", params={"format": "csv"})
    assert csv_.status_code == 200 and "New changeover sheet" in csv_.content.decode("utf-8-sig")
