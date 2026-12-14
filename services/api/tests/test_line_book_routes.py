"""Line book routes (brief 202): validation, scopes and the audit export format, without a database. The full flow with
RLS, teams and Management of change is in tests/e2e/test_line_book.py."""
from __future__ import annotations

import uuid

from api.routes import line_book as routes

READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


def _client(scopes):
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=scopes)
    return c


def test_validation_without_a_database():
    c = _client(WRITE)
    pid, sid, cid = (str(uuid.uuid4()) for _ in range(3))
    assert c.post(f"/plants/{pid}/book/pages", json={"title": "", "your_name": "E"}).status_code == 422
    assert c.post(f"/plants/{pid}/book/pages", json={"title": "x"}).status_code == 422                 # a name is required
    assert c.post(f"/book/pages/{pid}/sections", json={"type": "", "your_name": "E"}).status_code == 422
    assert c.put(f"/book/sections/{sid}", json={"content": "text", "your_name": "E"}).status_code == 422
    assert c.put(f"/book/sections/{sid}", json={"content": {}, "base_version": -1, "your_name": "E"}).status_code == 422
    assert c.post(f"/book/sections/{sid}/revert", json={"version": 0, "your_name": "E"}).status_code == 422
    assert c.post(f"/book/sections/{sid}/changes", json={"content": {}, "reason": "x" * 2001, "your_name": "E"}).status_code == 422
    assert c.post(f"/book/changes/{cid}/decisions", json={"team_id": pid, "decision": "maybe", "your_name": "E"}).status_code == 422
    assert c.post(f"/book/changes/{cid}/comments", json={"text": "", "your_name": "E"}).status_code == 422
    assert c.post(f"/plants/{pid}/book/settings/settings/make-general", json={"reason": "", "your_name": "E"}).status_code == 422
    assert c.get(f"/plants/{pid}/book/audit", params={"format": "xlsx"}).status_code == 422
    assert c.get(f"/plants/{pid}/book/changes", params={"status": "nope"}).status_code == 422


def test_read_only_scope_cannot_change_anything():
    c = _client(READ)
    pid, sid, cid = (str(uuid.uuid4()) for _ in range(3))
    for method, url, body in (
            ("post", f"/plants/{pid}/book/pages", {"title": "x", "your_name": "E"}),
            ("put", f"/book/sections/{sid}", {"content": {"text": "x"}, "your_name": "E"}),
            ("post", f"/book/sections/{sid}/changes", {"content": {"text": "x"}, "reason": "r", "your_name": "E"}),
            ("post", f"/book/changes/{cid}/decisions", {"team_id": pid, "decision": "approve", "your_name": "E"}),
            ("post", f"/book/acks/{cid}/ack", None),
            ("put", f"/plants/{pid}/book/settings/faq", {"controlled": True})):
        assert getattr(c, method)(url, **({"json": body} if body is not None else {})).status_code == 403, url


def test_audit_csv_guards_formulas_and_keeps_the_head():
    from datetime import datetime, timezone
    row = {"at": datetime(2026, 12, 14, tzinfo=timezone.utc), "page": "=HYPERLINK(x)", "section": "Settings", "event": "Saved",
           "version": 2, "who": "Dev", "detail": "+1 cell", "change_ref": None}
    body = routes.audit_csv([row]).decode("utf-8-sig").splitlines()
    assert body[0].split(",")[0] == "When (UTC)" and "'=HYPERLINK(x)" in body[1] and "'+1 cell" in body[1]
    assert routes.audit_pdf([row], title="All pages", today=datetime(2026, 12, 14).date()).startswith(b"%PDF")
