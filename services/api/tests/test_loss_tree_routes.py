"""Loss tree routes (brief 213): validation and scopes without a database. The full flow (RLS, teams, approvals, history
re-roll-up) is in tests/e2e/test_loss_tree.py on Postgres."""
from __future__ import annotations

import uuid

from api.routes import loss_tree as routes

READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


def _client(scopes):
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=scopes)
    return c


def test_validation_without_a_database():
    c = _client(WRITE)
    pid, cid = str(uuid.uuid4()), str(uuid.uuid4())
    node = {"id": "a", "name": "Jam", "big_loss": "minor_stops"}
    assert c.put(f"/plants/{pid}/loss-tree", json={"nodes": [node]}).status_code == 422                       # a name is required
    assert c.put(f"/plants/{pid}/loss-tree", json={"nodes": [{**node, "big_loss": "sparkles"}], "your_name": "E"}).status_code == 422
    assert c.put(f"/plants/{pid}/loss-tree", json={"nodes": [{**node, "name": ""}], "your_name": "E"}).status_code == 422
    assert c.post(f"/plants/{pid}/loss-tree/import", json={"csv_text": "", "your_name": "E"}).status_code == 422
    assert c.put(f"/plants/{pid}/loss-tree/fault-map", json={"lines": [{"code": ""}], "your_name": "E"}).status_code == 422
    assert c.post(f"/plants/{pid}/loss-tree/changes", json={"target": "tree", "proposed": {}, "title": "", "your_name": "E"}).status_code == 422
    assert c.post(f"/plants/{pid}/loss-tree/changes", json={"target": "other", "proposed": {}, "title": "x", "your_name": "E"}).status_code == 422
    assert c.post(f"/loss-tree/changes/{cid}/decisions", json={"team_id": pid, "decision": "maybe", "your_name": "E"}).status_code == 422
    assert c.get(f"/plants/{pid}/loss-tree/fault-map/suggest").status_code == 422                            # fault_code is required
    assert c.get(f"/plants/{pid}/loss-tree/fault-map/unmapped", params={"days": 0}).status_code == 422
    assert c.get(f"/plants/{pid}/loss-tree/changes", params={"status": "nope"}).status_code == 422


def test_a_name_is_required_to_change_anything():
    c = _client(WRITE)
    pid = str(uuid.uuid4())
    assert c.post(f"/plants/{pid}/loss-tree/start", json={}).status_code == 422


def test_read_only_scope_cannot_change_anything():
    c = _client(READ)
    pid, cid = str(uuid.uuid4()), str(uuid.uuid4())
    for method, url, body in (
            ("post", f"/plants/{pid}/loss-tree/start", {"your_name": "E"}),
            ("put", f"/plants/{pid}/loss-tree", {"nodes": [], "your_name": "E"}),
            ("post", f"/plants/{pid}/loss-tree/import", {"csv_text": "x", "your_name": "E"}),
            ("post", f"/plants/{pid}/loss-tree/go-live", {"your_name": "E"}),
            ("put", f"/plants/{pid}/loss-tree/fault-map", {"lines": [], "your_name": "E"}),
            ("post", f"/plants/{pid}/loss-tree/fault-map/import", {"csv_text": "x", "your_name": "E"}),
            ("post", f"/plants/{pid}/loss-tree/changes", {"target": "tree", "proposed": {}, "title": "t", "your_name": "E"}),
            ("post", f"/loss-tree/changes/{cid}/submit", {"your_name": "E"}),
            ("post", f"/loss-tree/changes/{cid}/withdraw", {"your_name": "E"}),
            ("post", f"/loss-tree/changes/{cid}/decisions", {"team_id": pid, "decision": "approve", "your_name": "E"})):
        assert getattr(c, method)(url, json=body).status_code == 403, url
