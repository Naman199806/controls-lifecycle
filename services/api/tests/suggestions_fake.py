"""In-memory stand-in for store.suggestions (brief 154): the same functions and shapes, per tenant, with the open-card
uniqueness of the real partial index. Shared by the route and e2e tests. The real queries are covered in
packages/store/tests/test_suggestions_db.py."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from store import suggestions as real
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.pagination import Page

SuggestionIn, Suggestion, SyncRow, SyncResult = real.SuggestionIn, real.Suggestion, real.SyncRow, real.SyncResult
KINDS, STATUSES = real.KINDS, real.STATUSES


class FakeSuggestions:
    SuggestionIn, Suggestion, SyncRow, SyncResult = SuggestionIn, Suggestion, SyncRow, SyncResult
    KINDS, STATUSES = KINDS, STATUSES

    def __init__(self, line_names: dict[str, str] | None = None):
        self.rows: dict[UUID, tuple[str, Suggestion]] = {}        # id -> (tenant, card)
        self.line_names = line_names if line_names is not None else {}
        self.seq = 0
        self.now: datetime | None = None                           # decision time; None: the real clock

    def _mine(self, s):
        return [x for t, x in self.rows.values() if t == str(s.tenant_id)]

    def _id(self) -> UUID:
        self.seq += 1
        return UUID(int=(1 << 120) + self.seq)                     # increasing, like UUIDv7

    def get(self, s, suggestion_id):
        got = self.rows.get(UUID(str(suggestion_id)))
        if got is None or got[0] != str(s.tenant_id):
            raise StoreNotFound(f"suggestion {suggestion_id} not found",
                                details={"table": "suggestion", "id": str(suggestion_id)})
        return got[1]

    def list_page(self, s, *, status="open", line_id=None, kind=None, cursor=None, limit=None):
        if status is not None and status not in STATUSES:
            raise StoreInvalidInput("bad status", details={"field": "status"})
        xs = [x for x in self._mine(s) if (status is None or x.status == status)
              and (line_id is None or x.line_id == UUID(str(line_id))) and (kind is None or x.kind == kind)]
        xs.sort(key=lambda x: x.id, reverse=True)
        start = int(cursor) if cursor else 0
        n = limit or 50
        return Page(items=xs[start:start + n], next_cursor=str(start + n) if start + n < len(xs) else None)

    def counts(self, s):
        out = {k: 0 for k in KINDS}
        for x in self._mine(s):
            if x.status == "open":
                out[x.kind] += 1
        return out

    def for_sync(self, s, line_id, *, now, quiet_days=60):
        return [SyncRow(x.id, x.kind, x.dedupe_key, x.status, x.expires_at, x.decided_at) for x in self._mine(s)
                if x.line_id == UUID(str(line_id))
                and (x.status == "open" or (x.decided_at and x.decided_at >= now - timedelta(days=quiet_days)))]

    def apply_sync(self, s, line_id, *, create, refresh, expire, expires_at, now):
        lid = UUID(str(line_id))
        made = fresh = gone = 0
        for item in create:
            if item.kind not in KINDS:
                raise StoreInvalidInput("bad kind", details={"field": "kind"})
            if any(x.line_id == lid and x.dedupe_key == item.dedupe_key and x.status == "open" for x in self._mine(s)):
                continue
            sid = self._id()
            self.rows[sid] = (str(s.tenant_id), Suggestion(
                id=sid, line_id=lid, line_name=self.line_names.get(str(lid)), kind=item.kind,
                dedupe_key=item.dedupe_key, title=item.title, why=item.why, citations=list(item.citations),
                action=dict(item.action), rule=item.rule, status="open", reject_reason=None, expired_reason=None,
                decided_by=None, decided_at=None, expires_at=expires_at, last_seen_at=now, created_at=now))
            made += 1
        for sid, item in refresh:
            t, x = self.rows.get(UUID(str(sid)), (None, None))
            if x is not None and x.status == "open":
                self.rows[x.id] = (t, replace(x, title=item.title, why=item.why, citations=list(item.citations),
                                              action=dict(item.action), expires_at=expires_at, last_seen_at=now))
                fresh += 1
        for sid, why in expire:
            t, x = self.rows.get(UUID(str(sid)), (None, None))
            if x is not None and x.status == "open":
                self.rows[x.id] = (t, replace(x, status="expired", expired_reason=why))
                gone += 1
        return SyncResult(created=made, refreshed=fresh, expired=gone)

    def _decide(self, s, suggestion_id, to, reason):
        x = self.get(s, suggestion_id)
        if x.status != "open":
            raise StoreInvalidTransition(f"suggestion is {x.status}, not open",
                                         details={"id": str(x.id), "from": x.status, "to": to})
        y = replace(x, status=to, reject_reason=reason, decided_by=UUID(str(s.user_id)),
                    decided_at=self.now or datetime.now(timezone.utc))
        self.rows[x.id] = (str(s.tenant_id), y)
        return y

    def accept(self, s, suggestion_id):
        return self._decide(s, suggestion_id, "accepted", None)

    def reject(self, s, suggestion_id, *, reason):
        why = " ".join(str(reason or "").split())
        if not why:
            raise StoreInvalidInput("say why", details={"field": "reason"})
        return self._decide(s, suggestion_id, "rejected", why)


def seed(fake: FakeSuggestions, s, line_id, *, now=None, items=None):
    """Write a few cards for a line through the same apply_sync a run uses."""
    now = now or datetime(2027, 1, 11, 5, 30, tzinfo=timezone.utc)
    items = items if items is not None else [
        SuggestionIn(kind="repeat_stop", dedupe_key=f"repeat_stop:m:{uuid4().hex[:4]}",
                     title="Open a problem report: E-101 on Filler", why="E-101 stopped Filler 3 times.",
                     rule="Repeat stop rule", action={"label": "Open an incident", "href": "/incidents/new?code=E-101"},
                     citations=[{"ref": "downtime_event:1", "label": "Stop on Jan 5 08:00"}]),
        SuggestionIn(kind="spare_at_risk", dedupe_key="spare_at_risk:1756-L61/B", title="Buy 2 more 1756-L61/B",
                     why="0 on the shelf against a target of 2.", rule="Spares rule",
                     action={"label": "Open spares", "href": "/spares?catalog=1756-L61%2FB"}, citations=[])]
    fake.apply_sync(s, line_id, create=items, refresh=[], expire=[], expires_at=now + timedelta(days=21), now=now)
