"""Brief 222: the recent stops a ticket can link to, and who may make a new label. Synthetic data, no database."""
from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import HTTPException

from api.routes import tickets as ticket_routes
from store import tickets as repo
from store.permissions import is_allowed

from test_stop_reasons_routes import M1, M2, NOW, env  # noqa: F401 - `env` is the fixture


def test_recent_stops_are_this_machines_last_7_days_newest_first_with_the_given_reason(env):
    c, who, src = env
    week_old = src.add(8 * 24 * 60, 5, fault="F1")
    older = src.add(300, 12, fault="F-401")
    newer = src.add(60, None)
    src.add(30, 5, machine=M2)
    assert c.post("/stop-reasons/sync", json={"items": [{"client_id": uuid4().hex, "stop_id": str(older), "reason_id": "jam"}]}).status_code == 200
    body = c.get(f"/machines/{M1}/stops").json()
    assert [x["stop_id"] for x in body] == [str(newer), str(older)]
    assert str(week_old) not in [x["stop_id"] for x in body]
    assert body[0]["minutes"] is None and body[0]["reason"] is None
    assert body[1]["minutes"] == 12 and body[1]["fault_code"] == "F-401" and body[1]["reason"]


def test_recent_stops_of_a_machine_that_is_not_yours_is_404(env):
    c, _, _ = env
    assert c.get(f"/machines/{uuid4()}/stops").status_code == 404


def test_a_new_label_is_one_the_plant_and_the_starters_do_not_have():
    assert repo.new_labels(["Safety", "jam", " Torque ", "torque"], ["jam"]) == ["torque"]


def test_only_some_roles_may_make_a_label():
    assert is_allowed("tickets.create_label", role="maintenance")
    assert not is_allowed("tickets.create_label", role="quality")


class _Resolver:
    def __init__(self, ok): self.ok = ok
    def allowed(self, principal, action): return self.ok


def test_without_the_right_only_existing_labels_pass(monkeypatch):
    monkeypatch.setattr(repo, "unknown_labels", lambda s, labels, **kw: repo.new_labels(labels, ["jam"]))
    ticket_routes._check_labels(None, None, _Resolver(False), ["jam", "safety"], plant_id=uuid4())
    ticket_routes._check_labels(None, None, _Resolver(True), ["brand new"], plant_id=uuid4())
    with pytest.raises(HTTPException) as e:
        ticket_routes._check_labels(None, None, _Resolver(False), ["brand new"], plant_id=uuid4())
    assert e.value.status_code == 403 and "label" in e.value.detail
