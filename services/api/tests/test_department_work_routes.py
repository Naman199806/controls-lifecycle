"""Department work routes (brief 227): validation and scopes without a database. The full flow with RLS is in
tests/e2e/test_department_work.py."""
from __future__ import annotations

import uuid

from api.routes import department_work as routes

READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


def _client(scopes):
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=scopes)
    return c


def test_kinds_carry_department_team_sla_and_form():
    got = _client(READ).get("/department-work/kinds").json()
    kinds = {k["key"]: k for k in got["kinds"]}
    assert kinds["eng_change"]["department_key"] == "process_engineering"
    assert [f["key"] for f in kinds["eng_change"]["fields"]] == ["what", "why", "affected"]
    assert got["existing_kinds"]["work_order"] == "maintenance"
    assert len(got["departments"]) == 8


def test_validation_without_a_database():
    c = _client(WRITE)
    i = str(uuid.uuid4())
    assert c.post(f"/plants/{i}/department-work", json={"your_name": "E", "kind_key": "leave_request"}).status_code == 422
    assert c.post(f"/plants/{i}/department-work", json={"kind_key": "kaizen"}).status_code == 422
    assert c.get(f"/departments/hr/work?plant_id={i}").status_code == 422
    assert c.put(f"/stops/{i}/cause", json={"your_name": "E", "department_key": "maintenance"}).status_code == 422
    assert c.post(f"/department-work/{i}/decisions", json={"your_name": "E", "team_id": i, "decision": "maybe"}).status_code == 422


def test_read_only_scope_cannot_change_anything():
    c = _client(READ)
    i = str(uuid.uuid4())
    assert c.post(f"/plants/{i}/department-work", json={"your_name": "E", "kind_key": "kaizen"}).status_code == 403
    assert c.post(f"/department-work/{i}/project", json={"your_name": "E"}).status_code == 403
    assert c.post(f"/plants/{i}/department-work/escalate", json={"your_name": "E"}).status_code == 403
    assert c.put(f"/stops/{i}/cause", json={"your_name": "E"}).status_code == 403
