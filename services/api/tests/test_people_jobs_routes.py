"""Brief 330: members carry names and jobs, invites carry a job and line, and removal counts on the next request.
Sample data only."""
from __future__ import annotations

from uuid import uuid4

from tenants_harness import make_tenant_client


def _company():
    env = make_tenant_client()
    owner = str(uuid4())
    env.repo.people[owner] = ("Olive Owner", "owner@sample.test")
    t = env.call("POST", "/tenants", owner, json={"name": "Sample Co"}).json()
    return env, t["id"], owner


def _join(env, tid, owner, email, **invite):
    who = str(uuid4())
    env.repo.people[who] = (None, email)
    token = env.call("POST", f"/tenants/{tid}/invites", owner, json={"email": email, **invite}).json()["token"]
    return who, env.call("POST", f"/invites/{token}/accept", who, json={"name": "Sam Sample"})


def test_invite_carries_job_and_line_and_accept_returns_them():
    env, tid, owner = _company()
    line = str(uuid4())
    env.repo.lines.add(line)
    _, got = _join(env, tid, owner, "op@sample.test", job="operator", line_id=line)
    assert got.status_code == 200
    assert (got.json()["job"], got.json()["line_id"]) == ("operator", line)


def test_accept_without_a_body_still_works():
    env, tid, owner = _company()
    token = env.call("POST", f"/tenants/{tid}/invites", owner, json={"email": "a@sample.test"}).json()["token"]
    assert env.call("POST", f"/invites/{token}/accept", str(uuid4())).status_code == 200


def test_unknown_job_is_422():
    env, tid, owner = _company()
    r = env.call("POST", f"/tenants/{tid}/invites", owner, json={"email": "a@sample.test", "job": "boss"})
    assert r.status_code == 422


def test_members_see_names_owners_see_emails():
    env, tid, owner = _company()
    who, _ = _join(env, tid, owner, "op@sample.test")
    mine = {m["user_id"]: m for m in env.call("GET", f"/tenants/{tid}/members", who).json()["items"]}
    assert mine[owner]["name"] == "Olive Owner" and mine[owner]["email"] is None
    theirs = {m["user_id"]: m for m in env.call("GET", f"/tenants/{tid}/members", owner).json()["items"]}
    assert (theirs[who]["name"], theirs[who]["email"]) == ("Sam Sample", "op@sample.test")


def test_only_owners_and_admins_see_and_cancel_pending_invites():
    env, tid, owner = _company()
    who, _ = _join(env, tid, owner, "op@sample.test")
    env.call("POST", f"/tenants/{tid}/invites", owner, json={"email": "late@sample.test", "job": "technician"})
    assert env.call("GET", f"/tenants/{tid}/invites", who).status_code == 403
    items = env.call("GET", f"/tenants/{tid}/invites", owner).json()["items"]
    assert [(i["email"], i["job"]) for i in items] == [("late@sample.test", "technician")]
    assert env.call("DELETE", f"/tenants/{tid}/invites/{items[0]['id']}", who).status_code == 403
    assert env.call("DELETE", f"/tenants/{tid}/invites/{items[0]['id']}", owner).status_code == 204
    assert env.call("GET", f"/tenants/{tid}/invites", owner).json()["items"] == []


def test_owner_changes_a_job_and_a_member_cannot():
    env, tid, owner = _company()
    who, _ = _join(env, tid, owner, "op@sample.test", job="operator")
    assert env.call("PATCH", f"/tenants/{tid}/members/{who}", who, json={"job": "manager"}).status_code == 403
    assert env.call("PATCH", f"/tenants/{tid}/members/{who}", owner, json={"job": "supervisor"}).status_code == 204
    assert env.repo.jobs[who][0] == "supervisor"
    assert env.call("PATCH", f"/tenants/{tid}/members/{who}", who, json={"name": "Sammy"}).status_code == 204
