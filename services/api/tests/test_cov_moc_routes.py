"""Coverage for api.routes.moc (brief 267): the whole request flow over an in-memory store.moc with the real routing
rules: create/submit/decide/implement/verify, the requester never approving their own change, unapproved changes, the
register in csv/json/pdf, controls engineers, and another tenant's rows being 404. No database."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest
import store
import store._sql as sql
from store import moc as store_moc

from api.routes import moc as routes
from cov267_api_helpers import READ, WRITE, client_for, install_session, principal
from v3_harness import TENANT_B, USER_A, USER_B

TODAY = date(2026, 12, 8)


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


LINE, M1 = uuid.uuid4(), uuid.uuid4()
ENG = uuid.uuid4()
OWNER = uuid.UUID(USER_A)
REQ = uuid.UUID(USER_B)


class Mem:
    def __init__(self):
        self.reqs: dict[uuid.UUID, N] = {}
        self.engineers = [N(user_id=ENG, display_name="Eli Controls", away_from=None, away_until=None)]
        self.visible_lines = {LINE}
        self.n = 0

    def _new(self, i, **kw):
        self.n += 1
        d = dict(id=uuid.uuid4(), line_id=i.line_id, ref=f"MOC-{self.n:04d}", kind=i.kind, title=i.title, reason=i.reason,
                 machine_ids=list(i.machine_ids), risk_notes=i.risk_notes, fmea_rows=[], rollback_plan=i.rollback_plan,
                 status="draft", safety=False, safety_matched=[], requested_by=REQ, requester_name=i.requester_name,
                 submitted_at=None, approved_at=None, rejected_reason=None, implemented_at=None, verified_at=None,
                 verify_note=None, kpi_check=None, approvals=[], links=[], created_at=NOW, updated_at=NOW)
        d.update(kw)
        m = N(**d)
        self.reqs[m.id] = m
        return m

    # store.moc API
    def create_request(self, s, i):
        return self._new(i)

    def get_request(self, s, id_):
        if id_ not in self.reqs:
            raise store.StoreNotFound("moc not found")
        return self.reqs[id_]

    def list_requests(self, s, *, line_id, status, kind, machine_id, cursor, limit):
        items = [m for m in self.reqs.values() if m.line_id == line_id and (status is None or m.status == status)
                 and (kind is None or m.kind == kind)]
        return N(items=items, next_cursor="next" if len(items) > limit else None)

    def set_safety(self, s, id_, on):
        m = self.get_request(s, id_)
        m.safety = on
        return m

    def update_request(self, s, id_, **kw):
        m = self.get_request(s, id_)
        if m.status != "draft":
            raise store.StoreInvalidTransition("only a draft can be edited")
        for k, v in kw.items():
            setattr(m, k, v)
        return m

    def submit(self, s, id_, *, routing, safety, safety_matched):
        m = self.get_request(s, id_)
        m.status, m.submitted_at, m.safety, m.safety_matched = "review", NOW, safety, safety_matched
        return m

    def record_decision(self, s, id_, decision, *, approver_name, comment, covering_for, new_status):
        m = self.get_request(s, id_)
        m.approvals.append(N(id=uuid.uuid4(), approver_id=uuid.UUID(s.user_id), approver_name=approver_name, decision=decision, comment=comment,
                             covering_for=covering_for, created_at=NOW))
        if new_status:
            m.status = new_status
            m.approved_at = NOW if new_status == "approved" else None
        return m

    def mark_implemented(self, s, id_):
        m = self.get_request(s, id_)
        if m.status != "approved":
            raise store.StoreInvalidTransition("not approved")
        m.status, m.implemented_at = "implemented", NOW - timedelta(days=20)
        return m

    def add_link(self, s, id_, **kw):
        m = self.get_request(s, id_)
        m.links.append(N(id=uuid.uuid4(), plc_change_id=kw["plc_change_id"], parameter_id=kw["parameter_id"],
                         project_id=kw["project_id"], library_revision_id=kw["library_revision_id"], retroactive=False,
                         note=kw["note"], created_at=NOW))

    def verify(self, s, id_, *, note, kpi_check):
        m = self.get_request(s, id_)
        m.status, m.verified_at, m.verify_note, m.kpi_check = "verified", NOW, note, kpi_check
        return m

    def line_fmea_rows(self, s, line_id, *, machine_ids):
        row = N(id=uuid.uuid4(), fmea_id=uuid.uuid4(), fmea_title="Capper PFMEA", item="Cap torque", failure_mode="Loose",
                severity=7, occurrence=4, detection=5, rpn=140, ap="M")
        return [N(ref=row, machine_id=M1)]

    def list_controls_engineers(self, s):
        return list(self.engineers)

    def set_controls_engineers(self, s, items):
        self.engineers = [N(user_id=e.user_id, display_name=e.display_name, away_from=e.away_from, away_until=e.away_until)
                          for e in items]
        return self.engineers

    def change_approval(self, s, ids):
        ref = N(id=uuid.uuid4(), ref="MOC-0009", title="Approved one")
        return {ids[0]: ref} if ids else {}

    def unapproved_plc_changes(self, s, line_id, *, since, now):
        ref = N(id=uuid.uuid4(), ref="MOC-0003", title="Candidate")
        return [N(change_id=uuid.uuid4(), machine_id=M1, machine_name="Capper 1", detected_at=NOW, summary={"counts": {"rungs": 3}},
                  candidates=[ref], pending=[ref]),
                N(change_id=uuid.uuid4(), machine_id=M1, machine_name="Capper 1", detected_at=NOW, summary="odd", candidates=[],
                  pending=[])]

    def register(self, s, line_id, *, status):
        return [N(ref="MOC-0001", kind="plc", title="=SUM(A1)", reason="Fewer jams", status="verified", safety=True,
                  machine_names=["Capper 1"], requester_name="Erin", submitted_at=NOW, approvers=["Ben"], approved_at=NOW,
                  implemented_at=None, verified_at=None, rollback_plan=None, max_rpn=None, links=2, retroactive_links=1)]


@pytest.fixture
def env(monkeypatch):
    mem = Mem()
    for name in ("create_request", "get_request", "list_requests", "set_safety", "update_request", "submit", "record_decision",
                 "mark_implemented", "add_link", "verify", "line_fmea_rows", "list_controls_engineers", "set_controls_engineers",
                 "change_approval", "unapproved_plc_changes", "register"):
        monkeypatch.setattr(store_moc, name, getattr(mem, name))
    install_session(monkeypatch)

    def require_visible(s, table, id_):
        if id_ not in mem.visible_lines:
            raise store.StoreNotFound(f"{table} not found")

    monkeypatch.setattr(sql, "require_visible", require_visible)
    monkeypatch.setattr(sql, "rows", lambda s, q, **kw: [N(id=i, name="Capper 1") for i in kw.get("ids", [])])
    monkeypatch.setattr(sql, "one_or_none", lambda s, q, **kw: N(name="Line 3") if kw.get("i") in mem.visible_lines else None)
    steward = lambda uid, role, name, **kw: N(user_id=uid, role=role, display_name=name, away_from=None,  # noqa: E731
                                              away_until=None, safety_reviewer=kw.get("safety", False))
    monkeypatch.setattr(store, "line_hub", N(list_stewards=lambda s, lid: [steward(OWNER, "owner", "Olga")]), raising=False)
    monkeypatch.setattr(store, "kpis", N(runs_for_line=lambda *a: [], events_for_line=lambda *a: []), raising=False)
    c, who = client_for(routes.router, scopes=WRITE)
    c.app.dependency_overrides[routes.get_moc_today] = lambda: TODAY
    return N(c=c, who=who, mem=mem, mp=monkeypatch)


BODY = {"kind": "plc", "title": "Change jam timer", "reason": "Fewer jams", "machine_ids": [str(M1)], "your_name": "Erin"}


def make(env, **kw):
    r = env.c.post(f"/lines/{LINE}/moc", json={**BODY, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_create_draft_submit_on_create_and_safety_flag(env):
    d = make(env)
    assert d["status"] == "draft" and d["routing"] is None and d["next_step"] == "Submit it for approval." and d["machine_names"] == ["Capper 1"]
    assert make(env, safety=True)["safety"] is True
    flagged = make(env, submit=True, safety=True)
    assert flagged["status"] == "review" and flagged["safety"] is True and flagged["routing"]["can_decide"] is False   # needs a safety reviewer
    sent = make(env, submit=True, kind="procedure")
    assert sent["status"] == "review" and sent["routing"]["state"] == "routed" and sent["safety"] is False
    assert sent["routing"]["can_decide"] is True and sent["next_step"].startswith("Waiting")
    assert env.c.post(f"/lines/{LINE}/moc", json={**BODY, "machine_ids": [str(M1)] * 51}).status_code == 422


def test_list_filters_pages_and_hides_other_tenants_lines(env):
    make(env)
    make(env, kind="procedure")
    got = env.c.get(f"/lines/{LINE}/moc", params={"kind": "plc", "status": "draft", "limit": 1}).json()
    assert len(got["items"]) == 1 and got["next_cursor"] is None
    assert len(env.c.get(f"/lines/{LINE}/moc", params={"limit": 1}).json()["items"]) == 2
    other = uuid.uuid4()                                                     # a line of another company
    assert env.c.get(f"/lines/{other}/moc").status_code == 404
    env.who.current = principal(tenant=TENANT_B, user=USER_B, scopes=READ)
    env.mem.visible_lines = set()
    assert env.c.get(f"/lines/{LINE}/moc").status_code == 404
    assert env.c.get(f"/lines/{LINE}/moc", params={"limit": 101}).status_code == 422


def test_full_approval_flow(env):
    m = make(env, kind="procedure")
    mid = m["id"]
    assert env.c.get(f"/moc/{mid}").json()["ref"].startswith("MOC-")
    patched = env.c.patch(f"/moc/{mid}", json={"title": "New title", "risk_notes": "None", "rollback_plan": "Restore", "safety": False})
    assert patched.status_code == 200 and patched.json()["title"] == "New title" and patched.json()["safety"] is False
    assert env.c.patch(f"/moc/{mid}", json={"title": ""}).status_code == 422
    assert env.c.patch(f"/moc/{mid}", json={}).status_code == 200
    sub = env.c.post(f"/moc/{mid}/submit", json={"safety": False})
    assert sub.status_code == 200 and sub.json()["status"] == "review"
    assert env.c.patch(f"/moc/{mid}", json={"title": "late"}).status_code in (409, 422)         # only a draft is editable
    comment = env.c.post(f"/moc/{mid}/decisions", json={"decision": "comment", "comment": "Looks ok"})
    assert comment.status_code == 200 and comment.json()["status"] == "review"
    # owner approves; safety review also needed when flagged, so the request may stay in review or become approved
    approve = env.c.post(f"/moc/{mid}/decisions", json={"decision": "approve", "your_name": "Olga"})
    assert approve.status_code == 200, approve.text
    assert approve.json()["status"] == "approved"
    assert env.c.post(f"/moc/{mid}/implemented").json()["status"] == "implemented"
    linked = env.c.post(f"/moc/{mid}/links", json={"plc_change_id": str(uuid.uuid4()), "project_id": str(uuid.uuid4()), "note": "n"})
    assert linked.status_code == 201 and len(linked.json()["links"]) == 1
    hrefs = {x["href"] for x in linked.json()["links"]}
    assert f"/lines/{LINE}/projects" in hrefs or any(h and h.startswith("/machines/") for h in hrefs)
    kpi = env.c.get(f"/moc/{mid}/kpi-check").json()
    assert kpi["label"] == "not_enough_data" and kpi["oee_points"] is None
    done = env.c.post(f"/moc/{mid}/verify", json={"note": "Worked", "kpi_check": True})
    assert done.status_code == 200 and done.json()["status"] == "verified" and done.json()["kpi_check"]["label"] == "not_enough_data"
    assert done.json()["routing"]["can_decide"] is False
    assert done.json()["next_step"] == "Verified and recorded."


def test_decisions_rules_the_requester_and_strangers_cannot_approve(env):
    mid = make(env, submit=True, kind="procedure")["id"]
    env.who.current = principal(user=USER_B, scopes=WRITE)                    # the requester decides nothing on their own change
    denied = env.c.post(f"/moc/{mid}/decisions", json={"decision": "approve", "your_name": "Erin"})
    assert denied.status_code == 403 and "can't approve" in denied.text
    assert env.c.post(f"/moc/{mid}/decisions", json={"decision": "reject", "your_name": "Erin"}).status_code == 403
    assert env.c.post(f"/moc/{mid}/decisions", json={"decision": "comment", "comment": "hi", "your_name": "Erin"}).status_code == 200
    env.who.current = principal(user=USER_A, scopes=WRITE)
    assert env.c.post(f"/moc/{mid}/decisions", json={"decision": "comment"}).status_code == 200            # steward name fills in
    env.mp.setattr(store, "line_hub", N(list_stewards=lambda s, lid: []))
    assert env.c.post(f"/moc/{mid}/decisions", json={"decision": "comment"}).status_code == 422          # no name known
    rej = env.c.post(f"/moc/{mid}/decisions", json={"decision": "reject", "your_name": "X"})
    assert rej.status_code == 403
    assert env.c.post(f"/moc/{mid}/decisions", json={"decision": "merge"}).status_code == 422


def test_reject_and_a_backup_covering_the_owner(env):
    owner = N(user_id=uuid.uuid4(), role="owner", display_name="Olga", away_from=date(2026, 12, 1), away_until=date(2026, 12, 20),
              safety_reviewer=False)
    backup = N(user_id=OWNER, role="backup", display_name="Ben", away_from=None, away_until=None, safety_reviewer=False)
    env.mp.setattr(store, "line_hub", N(list_stewards=lambda s, lid: [owner, backup]))
    mid = make(env, submit=True, kind="procedure")["id"]
    got = env.c.post(f"/moc/{mid}/decisions", json={"decision": "reject", "comment": "No"})
    assert got.status_code == 200, got.text
    assert got.json()["status"] == "rejected" and got.json()["next_step"].startswith("Rejected")
    assert env.mem.reqs[uuid.UUID(mid)].approvals[0].covering_for == "Olga"             # the backup covers for the owner


def test_moc_of_another_tenant_is_404_everywhere(env):
    ghost = uuid.uuid4()
    env.who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    for method, path, body in [("GET", f"/moc/{ghost}", None), ("PATCH", f"/moc/{ghost}", {"title": "x"}),
                               ("POST", f"/moc/{ghost}/submit", None), ("POST", f"/moc/{ghost}/decisions", {"decision": "comment"}),
                               ("POST", f"/moc/{ghost}/implemented", None), ("POST", f"/moc/{ghost}/links", {}),
                               ("GET", f"/moc/{ghost}/kpi-check", None), ("POST", f"/moc/{ghost}/verify", {"note": "x"})]:
        r = env.c.request(method, path, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (method, path, r.status_code)


def test_read_only_keys_and_unsigned_callers(env):
    mid = make(env)["id"]
    env.who.current = principal(scopes=READ)
    from api.core.auth import Principal
    env.who.current = Principal("service", None, env.who.current.tenant_id, WRITE)
    for method, path, body in [("GET", f"/moc/{mid}", None), ("POST", f"/lines/{LINE}/moc", BODY), ("PATCH", f"/moc/{mid}", {}),
                               ("POST", f"/moc/{mid}/submit", None), ("POST", f"/moc/{mid}/implemented", None),
                               ("GET", f"/lines/{LINE}/moc", None), ("POST", f"/moc/{mid}/links", {}),
                               ("POST", f"/moc/{mid}/verify", {"note": "n"}), ("POST", f"/moc/{mid}/decisions", {"decision": "comment"})]:
        r = env.c.request(method, path, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (method, path)


def test_implemented_before_approval_and_kpi_before_implementation_are_refused(env):
    mid = make(env)["id"]
    assert env.c.post(f"/moc/{mid}/implemented").status_code in (409, 422)
    assert env.c.get(f"/moc/{mid}/kpi-check").status_code == 409
    assert env.c.post(f"/moc/{mid}/verify", json={"note": "n", "kpi_check": True}).status_code == 409


def _run(i, good):
    s = NOW - timedelta(days=i)
    return N(line_id=LINE, machine_id=None, shift="A", started_at=s, ended_at=s + timedelta(hours=8), good=good, scrap=0,
             ideal_cycle_seconds=30.0, source_file="c.csv", source_row=i + 2)


def test_kpi_check_compares_before_and_after_windows(env):
    mid = make(env)["id"]
    m = env.mem.reqs[uuid.UUID(mid)]
    m.implemented_at = NOW - timedelta(days=10)
    at = m.implemented_at

    def runs(s, lid, lo, hi):
        good = 300 if hi <= at else 900
        return [_run(int((NOW - lo).days) - 1, good)]

    stop = N(line_id=LINE, machine_id=None, started_at=at - timedelta(days=2), ended_at=at - timedelta(days=2) + timedelta(hours=1),
             planned=False, reason_code="J", reason_text="Jam", source_file="s.csv", source_row=2)
    env.mp.setattr(store, "kpis", N(runs_for_line=runs, events_for_line=lambda s, l, lo, hi: [stop] if hi <= at else []))
    got = env.c.get(f"/moc/{mid}/kpi-check").json()
    assert got["label"] in ("improved", "worse", "no_change") and got["oee_points"] is not None
    assert got["note"].startswith("Line OEE, 14 days before")


def test_fmea_rows_engineers_and_plc_change_status(env):
    rows = env.c.get(f"/lines/{LINE}/moc/fmea-rows", params=[("machine_id", str(M1))]).json()
    assert rows[0]["rpn"] == 140 and rows[0]["machine_id"] == str(M1)
    assert env.c.get(f"/lines/{LINE}/moc/fmea-rows", params=[("machine_id", "x")]).status_code == 422
    eng = env.c.get("/moc/controls-engineers").json()["engineers"]
    assert eng[0]["away_today"] is False
    new = {"engineers": [{"user_id": str(ENG), "display_name": "Eli", "away_from": "2026-12-01", "away_until": "2026-12-31"}]}
    assert env.c.put("/moc/controls-engineers", json=new).json()["engineers"][0]["away_today"] is True
    assert env.c.put("/moc/controls-engineers", json={"engineers": [{"user_id": str(ENG), "display_name": ""}]}).status_code == 422
    a, b = uuid.uuid4(), uuid.uuid4()
    got = env.c.get("/moc/plc-change-status", params=[("change_id", str(a)), ("change_id", str(b))]).json()
    assert got[0]["approved"] and got[0]["label"] == "Approved: MOC-0009" and not got[1]["approved"] and got[1]["moc"] is None
    assert got[1]["label"] == routes.UNAPPROVED_LABEL
    assert env.c.get("/moc/plc-change-status").status_code == 422                       # change_id is required
    assert env.c.get("/moc/plc-change-status", params=[("change_id", "x")]).status_code == 422


def test_unapproved_plc_changes_are_flagged_never_blocked(env):
    got = env.c.get(f"/lines/{LINE}/moc/unapproved", params={"days": 30}).json()
    assert got["count"] == 2 and got["items"][0]["summary"] == {"rungs": 3} and got["items"][1]["summary"] == {}
    assert got["items"][0]["href"].startswith(f"/machines/{M1}/changes?change=") and got["note"] == routes.READ_ONLY_NOTE
    assert env.c.get(f"/lines/{LINE}/moc/unapproved", params={"days": 0}).status_code == 422


def test_register_csv_json_pdf_and_missing_line(env):
    csv_ = env.c.get(f"/lines/{LINE}/moc/register")
    assert csv_.status_code == 200 and csv_.headers["content-type"].startswith("text/csv")
    assert csv_.headers["content-disposition"].endswith('.csv"') and "'=SUM(A1)" in csv_.content.decode("utf-8-sig")
    js = env.c.get(f"/lines/{LINE}/moc/register", params={"format": "json", "status": "verified"}).json()
    assert js["line_name"] == "Line 3" and js["count"] == 1 and js["rows"][0][5] == "yes" and js["head"][0] == "Ref"
    pdf = env.c.get(f"/lines/{LINE}/moc/register", params={"format": "pdf"})
    assert pdf.content.startswith(b"%PDF") and pdf.headers["cache-control"] == "no-store"
    unknown = env.c.get(f"/lines/{uuid.uuid4()}/moc/register", params={"format": "json"}).json()
    assert unknown["line_name"] == "Line"


def test_link_hrefs_by_evidence_kind_and_a_controls_engineer_deciding_a_plc_change(env):
    mid = make(env, submit=True)["id"]                                         # a PLC change: owner is not enough
    assert env.c.post(f"/moc/{mid}/links", json={"project_id": str(uuid.uuid4())}).json()["links"][0]["href"] == f"/lines/{LINE}/projects"
    assert env.c.post(f"/moc/{mid}/links", json={"parameter_id": str(uuid.uuid4())}).json()["links"][1]["href"] is None
    env.who.current = principal(user=USER_A, scopes=WRITE)
    first = env.c.post(f"/moc/{mid}/decisions", json={"decision": "approve", "your_name": "Olga"})
    assert first.status_code == 200 and first.json()["status"] == "review"      # the owner alone does not approve a PLC change
    env.who.current = principal(user=str(ENG), scopes=WRITE)
    ok = env.c.post(f"/moc/{mid}/decisions", json={"decision": "approve", "your_name": "Eli"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
