"""In-memory stand-ins for store.papercuts and store.wins (same checks). The SQL and RLS run in
packages/store/tests/test_papercuts_db.py."""
from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import UUID, uuid4

from store import papercuts as real
from store import wins as real_wins
from store.errors import StoreNotFound
from store.tenants import TenantForbidden

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)


class FakePapercuts:
    PapercutIn = real.PapercutIn

    def __init__(self, admins=()):
        self.admins = {str(a) for a in admins}
        self.rows: list[dict] = []

    def _admin(self, s, what):
        if str(s.user_id) not in self.admins:
            raise TenantForbidden(f"Only owners and admins can {what}", details={"action": what})

    def _map(self, r):
        return real.Papercut(r["id"], r["user_id"], r["text"], r["page"], r["role"], r["shot"] is not None, r["status"],
                             r["reply"], r["replied_at"], r["seen"], r["at"])

    def _mine(self, s):
        return [r for r in self.rows if r["tenant"] == str(s.tenant_id)]

    def create(self, s, p):
        c = real.check_new(p)
        r = dict(id=uuid4(), tenant=str(s.tenant_id), user_id=UUID(str(s.user_id)), text=c.text, page=c.page,
                 role=c.role, shot=c.screenshot, status="new", reply=None, replied_at=None, seen=False, at=NOW)
        self.rows.append(r)
        return self._map(r)

    def list_mine(self, s, limit=50):
        return [self._map(r) for r in reversed(self._mine(s)) if str(r["user_id"]) == str(s.user_id)][:limit]

    def list_all(self, s, status=None, limit=50, before=None):
        self._admin(s, "read the papercuts list")
        out = [r for r in reversed(self._mine(s)) if status is None or r["status"] == status]
        if before is not None:
            ids = [r["id"] for r in out]
            out = out[ids.index(before) + 1:] if before in ids else out
        return [self._map(r) for r in out][:limit]

    def get_screenshot(self, s, papercut_id):
        r = next((r for r in self._mine(s) if r["id"] == papercut_id and r["shot"]), None)
        if r is None:
            raise StoreNotFound("no screenshot", details={})
        if str(r["user_id"]) != str(s.user_id):
            self._admin(s, "see another person's screenshot")
        return r["shot"]

    def respond(self, s, papercut_id, status, reply):
        self._admin(s, "answer a papercut")
        st, rp = real.check_response(status, reply)
        r = next((r for r in self._mine(s) if r["id"] == papercut_id), None)
        if r is None:
            raise StoreNotFound("not found", details={})
        r["status"] = st or r["status"]
        if rp:
            r["reply"], r["replied_at"], r["seen"] = rp, NOW, False
        return self._map(r)

    def mark_replies_seen(self, s):
        for r in self._mine(s):
            if str(r["user_id"]) == str(s.user_id) and r["reply"]:
                r["seen"] = True


class FakeWins:
    """Counts keyed by the caller's user id: whatever the request says, only the caller's own row can come back."""
    def __init__(self, by_user):
        self.by_user = by_user
        self.asked: list[str] = []

    def for_me(self, s, week=None, today=None):
        self.asked.append(str(s.user_id))
        key, a, b = real_wins.parse_week(week, today or date(2026, 12, 18))
        t, pm, rounds, fixes, projects = self.by_user.get(str(s.user_id), (0, 0, 0, 0, []))
        return real_wins.compose(key, a, b, t, pm, rounds, fixes, projects)
