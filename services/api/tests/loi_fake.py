"""In-memory stand-in for ``store.loi`` (brief 135). Reuses the store's own checks (``clean``, transitions) so the
fake cannot drift on the rules; packages/store/tests/test_loi_db.py covers the real SQL."""
from __future__ import annotations

import secrets
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta

from store import loi as real
from store.errors import StoreInvalidTransition, StoreNotFound
from store.pagination import Page


class FakeLois:
    LINK_DAYS = real.LINK_DAYS
    REMIND_AFTER_DAYS = real.REMIND_AFTER_DAYS
    STATUSES = real.STATUSES
    clean = staticmethod(real.clean)
    days_since_sent = staticmethod(real.days_since_sent)
    needs_reminder = staticmethod(real.needs_reminder)
    deck_line = staticmethod(real.deck_line)
    LoiIn = real.LoiIn
    LoiCriterionIn = real.LoiCriterionIn

    def __init__(self, now: datetime):
        self.rows: dict = {}
        self.now = now

    @contextmanager
    def session(self):
        yield object()

    def _put(self, x: real.Loi) -> real.Loi:
        x = replace(x, updated_at=self.now)
        self.rows[x.id] = x
        return x

    def create(self, s, x, *, created_by=None):
        c = real.clean(x)
        return self._put(real.Loi(
            id=real.uuid7(), plant_name=c.plant_name, contact_name=c.contact_name, contact_title=c.contact_title,
            contact_email=c.contact_email, line_name=c.line_name, pilot_start=c.pilot_start, pilot_days=c.pilot_days,
            success_criteria=c.success_criteria, price_after_pilot=c.price_after_pilot, currency=c.currency,
            status="draft", sent_at=None, signed_on=None, decided_at=None, signed_file_ref=None, notes=c.notes,
            link_nonce=None, link_expires_at=None, created_by=created_by, created_at=self.now, updated_at=self.now))

    def get(self, s, loi_id):
        if loi_id not in self.rows:
            raise StoreNotFound(f"letter of intent {loi_id} not found")
        return self.rows[loi_id]

    def link_target(self, s, loi_id):
        return self.rows.get(loi_id)

    def list_lois(self, s, *, status=None, cursor=None, limit=None):
        if status is not None and status not in real.STATUSES:
            raise real.StoreInvalidInput("bad status")
        items = sorted((r for r in self.rows.values() if status in (None, r.status)), key=lambda r: r.id)
        start, n = int(cursor or 0), limit or 50
        return Page(items=items[start:start + n], next_cursor=str(start + n) if start + n < len(items) else None)

    def _move(self, loi_id, to):
        cur = self.get(None, loi_id)
        if cur.status not in real._FROM[to]:
            raise StoreInvalidTransition(f"a letter that is {cur.status} cannot become {to}")
        return cur

    def update(self, s, loi_id, x):
        cur = self.get(s, loi_id)
        if cur.status != "draft":
            raise StoreInvalidTransition("only a draft letter can be edited")
        c = real.clean(x)
        return self._put(replace(cur, plant_name=c.plant_name, contact_name=c.contact_name,
                                 contact_title=c.contact_title, contact_email=c.contact_email, line_name=c.line_name,
                                 pilot_start=c.pilot_start, pilot_days=c.pilot_days,
                                 success_criteria=c.success_criteria, price_after_pilot=c.price_after_pilot,
                                 currency=c.currency, notes=c.notes if c.notes is not None else cur.notes))

    def set_notes(self, s, loi_id, notes):
        return self._put(replace(self.get(s, loi_id), notes=(notes or "").strip() or None))

    def mark_sent(self, s, loi_id, now, *, link_days=real.LINK_DAYS):
        cur = self._move(loi_id, "sent")
        return self._put(replace(cur, status="sent", sent_at=now, link_nonce=secrets.token_hex(16),
                                 link_expires_at=now + timedelta(days=link_days)))

    def new_link(self, s, loi_id, now, *, link_days=real.LINK_DAYS):
        cur = self.get(s, loi_id)
        if cur.status not in ("sent", "signed"):
            raise StoreInvalidTransition("a link is made when the letter is sent")
        return self._put(replace(cur, link_nonce=secrets.token_hex(16), link_expires_at=now + timedelta(days=link_days)))

    def stop_link(self, s, loi_id):
        return self._put(replace(self.get(s, loi_id), link_nonce=None, link_expires_at=None))

    def mark_signed(self, s, loi_id, *, signed_file_ref, signed_on, now):
        ref = real._text(signed_file_ref, "signed_file_ref", real.MAX_REF)
        cur = self._move(loi_id, "signed")
        return self._put(replace(cur, status="signed", signed_file_ref=ref, signed_on=signed_on, decided_at=now))

    def mark_declined(self, s, loi_id, now):
        return self._put(replace(self._move(loi_id, "declined"), status="declined", decided_at=now))

    def mark_expired(self, s, loi_id, now):
        return self._put(replace(self._move(loi_id, "expired"), status="expired", decided_at=now))

    def summary(self, s, now, *, max_reminders=50):
        counts = {k: 0 for k in real.STATUSES}
        for r in self.rows.values():
            counts[r.status] += 1
        due = sorted((r for r in self.rows.values() if real.needs_reminder(r, now)), key=lambda r: (r.sent_at, r.id))
        return real.LoiSummary(counts=counts, signed=counts["signed"], deck_line=real.deck_line(counts["signed"]),
                               reminders=due[:max_reminders])
