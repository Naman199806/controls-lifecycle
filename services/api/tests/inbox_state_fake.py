"""In-memory stand-in for store.inbox_state (same checks and pruning). The real repository and its RLS are covered in
packages/store/tests/test_inbox_state_db.py."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from store import inbox_state as real

UTC = timezone.utc


class FakeInboxState:
    EntryIn = real.EntryIn

    def __init__(self, clock=lambda: datetime(2026, 12, 18, 9, 0, tzinfo=UTC)):
        self.clock = clock
        self.rows: dict[tuple[str, str, str], real.Entry] = {}

    def _mine(self, s):
        return {k: v for k, v in self.rows.items() if k[0] == str(s.tenant_id) and k[1] == str(s.user_id)}

    def list_state(self, s, now=None):
        now = now or self.clock()
        keep = [e for e in self._mine(s).values()
                if (e.state == "done" and e.at >= now - timedelta(days=real.DONE_DAYS))
                or (e.state == "snoozed" and e.until >= now)]
        return sorted(keep, key=lambda e: e.at, reverse=True)

    def put_state(self, s, entries, now=None):
        now = now or self.clock()
        if not entries or len(entries) > real.MAX_BATCH:
            raise real.StoreInvalidInput("batch size", details={"field": "entries"})
        clean = [real.check_entry(e, now) for e in entries]
        for e in clean:
            k = (str(s.tenant_id), str(s.user_id), e.item_id)
            if e.state == "open":
                self.rows.pop(k, None)
            else:
                old = self.rows.get(k)
                self.rows[k] = real.Entry(e.item_id, e.state, e.until, now, e.snapshot or (old.snapshot if old else None))
        return self.list_state(s, now)
