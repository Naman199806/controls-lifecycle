"""In-memory stand-in for ``StoreEventRepo`` (brief 204): events, modes, the retry queue, channel test state and
digest facts, on top of the schedules' MemoryRepo. No database, no network."""
from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID, uuid4

from store import notification_rules as R
from store.notification_events import Modes, Settings, TeamInfo

from schedules_fakes import MemoryRepo, TENANT


class MemoryWorld(MemoryRepo):
    """``run.Repo`` plus the event repo in one object (``t.repo`` and ``t.events`` may be the same instance)."""

    def __init__(self, recipients, saved: Optional[dict] = None, clock=None, live=None):
        super().__init__(recipients, {}, clock=clock) if clock else super().__init__(recipients, {})
        self.saved = dict(saved or {})
        self.tested: set[str] = set(self.saved if live is None else live)
        self.enabled: set[str] = set(self.saved if live is None else live)
        self.test_log: list[tuple[str, bool, Optional[str]]] = []
        self._events: list = []
        self.processed: set = set()
        self._modes: dict[UUID, Modes] = {}
        self._settings = Settings()
        self.tickets: list = []
        self.teams: list[TeamInfo] = []
        self.signoffs: dict = {}
        self.member_team_map: dict = {}
        self.line_book: dict = {}

    # ---- run.Repo ----
    def channel_configs(self):
        return {c: dict(v) for c, v in self.saved.items() if c in self.tested and c in self.enabled}

    # ---- events repo ----
    def add_event(self, **kw):
        ev = R.Event(id=uuid4(), **kw)
        self._events.append(ev)
        return ev

    def open_events(self):
        return [e for e in self._events if e.id not in self.processed]

    def mark_processed(self, event_id):
        self.processed.add(event_id)

    def modes(self):
        return dict(self._modes)

    def set_mode(self, user_id, channel, mode, phone=None):
        cur = self._modes.get(user_id) or Modes()
        self._modes[user_id] = Modes({**cur.modes, channel: mode}, phone or cur.phone)

    def settings(self):
        return self._settings

    def set_safety_ignores_quiet(self, v):
        self._settings = Settings(v)

    def due(self, now: datetime):
        return [r for r in self.rows if r.status == "pending" and r.kind in ("event", "digest", "test")
                and (r.next_attempt_at is None or r.next_attempt_at <= now)]

    def sent_count_since(self, channel, since):
        return len([r for r in self.rows if r.channel == channel and r.status in ("sent", "failed")
                    and r.kind in ("event", "digest") and r.created_at >= since])

    def saved_channel_config(self, channel):
        return dict(self.saved[channel]) if channel in self.saved else None

    def record_test(self, channel, ok, error=None):
        self.test_log.append((channel, ok, error))
        if ok:
            self.tested.add(channel)
        else:
            self.tested.discard(channel)
            self.enabled.discard(channel)

    def turn_on(self, channel):
        assert channel in self.tested, "an admin can only turn a tested channel on"
        self.enabled.add(channel)

    def request_test(self, channel, user_id):
        from store.notifications import DeliveryIn

        self.claim(DeliveryIn(kind="test", channel=channel, dedupe_key=f"test:{channel}:{uuid4()}", subject="Racklore test message",
                              body="test", user_id=user_id, tenant_id=TENANT, status="pending"))

    def open_tickets(self):
        return list(self.tickets)

    def teams_with_shifts(self):
        return list(self.teams)

    def open_signoffs_by_team(self):
        return dict(self.signoffs)

    def member_teams(self):
        return dict(self.member_team_map)

    def line_book_to_acknowledge(self, user_id):
        return list(self.line_book.get(user_id, ()))
