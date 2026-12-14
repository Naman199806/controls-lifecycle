"""In-memory stand-in for store.notifications (same rules, errors and defaults; module-like functions taking a
session). Serves the API route tests and, through worker.schedules.StoreRepo(module=...), the e2e scenario.
The real repository, with RLS, is covered in packages/store/tests/test_notifications_db.py."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Callable, Optional
from uuid import UUID, uuid4

from store import notifications as real
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.pagination import Page
from store.personas import default_persona
from store.tenants import MANAGER_ROLES, TenantForbidden

UTC = timezone.utc


class FakeNotifications:
    # pure parts come straight from the real module
    KINDS, CHANNELS, STATUSES = real.KINDS, real.CHANNELS, real.STATUSES
    PrefIn, DeliveryIn, parse_schedule = real.PrefIn, real.DeliveryIn, real.parse_schedule
    OEM_MONTHLY_SCHEDULE = real.OEM_MONTHLY_SCHEDULE

    def __init__(self, clock: Callable[[], datetime] = lambda: datetime(2026, 12, 8, tzinfo=UTC)):
        self.clock = clock
        self.members: dict[tuple[str, str], dict[str, Any]] = {}
        self.prefs: dict[tuple[str, str], dict[str, Any]] = {}       # (tenant, user) -> {kind: row}
        self.channels: dict[tuple[str, str], dict[str, Any]] = {}
        self.rows: list[real.Delivery] = []

    # ---- setup ----
    def add_member(self, tenant_id, user_id, role="member", *, persona=None, email=None, owned=(), member=()):
        self.members[(str(tenant_id), str(user_id))] = dict(role=role, persona=persona, email=email,
                                                            owned=tuple(UUID(str(x)) for x in owned),
                                                            member=tuple(UUID(str(x)) for x in member))

    # ---- helpers ----
    def _role(self, s, user_id=None):
        m = self.members.get((str(s.tenant_id), str(user_id or s.user_id)))
        return m["role"] if m else None

    def _admin(self, s, action):
        if self._role(s) not in MANAGER_ROLES:
            raise TenantForbidden(f"only an owner or admin can {action}")

    def _persona(self, tenant_id, user_id):
        m = self.members.get((str(tenant_id), str(user_id)))
        if m is None:
            raise StoreNotFound(f"user {user_id} is not a member of this tenant")
        return m["persona"] or default_persona(m["role"])

    def _eff(self, tenant_id, user_id):
        rows = list(self.prefs.get((str(tenant_id), str(user_id)), {}).values())
        return real.effective_prefs(UUID(str(user_id)), self._persona(tenant_id, user_id), rows)

    # ---- preferences ----
    def get_prefs(self, s, user_id=None):
        uid = str(user_id or s.user_id)
        if uid != str(s.user_id):
            self._admin(s, "read another member's notification settings")
        return self._eff(s.tenant_id, uid)

    def set_prefs(self, s, user_id, items, *, quiet=None, tz="UTC"):
        if str(user_id) != str(s.user_id):
            self._admin(s, "change another member's notification settings")
        tz = real.check_tz(tz)
        if quiet is not None and quiet[0] == quiet[1]:
            raise StoreInvalidInput("quiet hours must start and end at different times")
        given = {p.kind: p for p in (real.check_pref(x) for x in items)}
        cur = self.get_prefs(s, user_id)
        out = {}
        for d in cur.items:
            p = given.get(d.kind) or real.PrefIn(d.kind, d.enabled, d.channels, d.schedule)
            out[d.kind] = SimpleNamespace(kind=p.kind, enabled=p.enabled, channels=list(p.channels),
                                          schedule=p.schedule, quiet_start=quiet[0] if quiet else None,
                                          quiet_end=quiet[1] if quiet else None, tz=tz)
        self.prefs[(str(s.tenant_id), str(user_id))] = out
        return self.get_prefs(s, user_id)

    def reset_prefs(self, s, user_id):
        if str(user_id) != str(s.user_id):
            self._admin(s, "reset another member's notification settings")
        self.prefs.pop((str(s.tenant_id), str(user_id)), None)
        return self.get_prefs(s, user_id)

    # ---- channels ----
    def _settings(self, channel, r):
        return real.ChannelSettings(channel=channel, enabled=bool(r and r["enabled"]),
                                    config=real._masked(channel, r["config"]) if r else {},
                                    updated_at=r["at"] if r else None, tested_at=r.get("tested_at") if r else None,
                                    last_test=dict(r.get("last_test") or {}) if r else {})

    def get_channels(self, s):
        self._admin(s, "read notification channels")
        return [self._settings(c, self.channels.get((str(s.tenant_id), c))) for c in real.SETTINGS_CHANNELS]

    def set_channel(self, s, channel, config, *, enabled=False):
        self._admin(s, "change notification channels")
        clean = real.check_channel_config(channel, config)
        old = self.channels.get((str(s.tenant_id), channel))
        same = bool(old and old["config"] == clean and old.get("tested_at"))
        row = {"enabled": bool(enabled and same), "config": clean, "at": self.clock(),
               "tested_at": old["tested_at"] if same else None, "last_test": old.get("last_test") if same else {}}
        self.channels[(str(s.tenant_id), channel)] = row
        return self._settings(channel, row)

    def set_channel_enabled(self, s, channel, enabled):
        self._admin(s, "change notification channels")
        r = self.channels.get((str(s.tenant_id), channel))
        if r is None:
            raise StoreNotFound(f"{channel} is not configured")
        if enabled and not r.get("tested_at"):
            raise StoreInvalidTransition(f"send a test message to {channel} first")
        r["enabled"] = bool(enabled)
        return self._settings(channel, r)

    def request_test(self, s, channel, *, to_user=None):
        self._admin(s, "send a test message")
        if (str(s.tenant_id), channel) not in self.channels:
            raise StoreNotFound(f"save the {channel} settings first")
        d = real.DeliveryIn(kind="test", channel=channel, dedupe_key=f"test:{channel}:{uuid4()}",
                            subject="Racklore test message", body="test", user_id=to_user or s.user_id,
                            tenant_id=s.tenant_id, status="pending")
        did = self.claim(s, d)
        return next(r for r in self.rows if r.id == did)

    def record_test(self, s, tenant_id, channel, ok, error=None):
        r = self.channels[(str(tenant_id), channel)]
        r["last_test"] = {"ok": ok, "error": error}
        r["tested_at"] = self.clock() if ok else None
        if not ok:
            r["enabled"] = False

    def delete_channel(self, s, channel):
        self._admin(s, "change notification channels")
        if self.channels.pop((str(s.tenant_id), channel), None) is None:
            raise StoreNotFound(f"{channel} is not configured")

    # ---- worker side (service role) ----
    def channel_configs(self, s, tenant_id):
        return {c: dict(r["config"]) for (t, c), r in self.channels.items()
                if t == str(tenant_id) and r["enabled"] and r.get("tested_at")}

    def recipients(self, s, tenant_id):
        out = []
        for (t, u), m in sorted(self.members.items()):
            if t != str(tenant_id):
                continue
            out.append(real.Recipient(user_id=UUID(u), email=m["email"], role=m["role"], prefs=self._eff(t, u),
                                      owned_lines=m["owned"], member_lines=m["member"]))
        return out

    def claim(self, s, d):
        d = real.check_delivery(d)
        if any(r.dedupe_key == d.dedupe_key for r in self.rows):
            return None
        now = self.clock()
        row = real.Delivery(id=uuid4(), tenant_id=UUID(str(d.tenant_id)) if d.tenant_id else None,
                            oem_org_id=d.oem_org_id, user_id=UUID(str(d.user_id)) if d.user_id else None, kind=d.kind,
                            channel=d.channel, dedupe_key=d.dedupe_key, subject=d.subject, body=d.body,
                            data=dict(d.data), status=d.status, attempts=0, error=None, created_at=now,
                            sent_at=now if d.status == "sent" else None, read_at=None)
        self.rows.append(row)
        return row.id

    def _set(self, delivery_id, **kw):
        for i, r in enumerate(self.rows):
            if r.id == delivery_id:
                self.rows[i] = replace(r, **kw)
                return self.rows[i]
        raise StoreNotFound("delivery not found")

    def finish(self, s, delivery_id, status, *, attempts, error=None, next_attempt_at=None):
        if status not in real.STATUSES:
            raise StoreInvalidInput("bad status")
        r = next(x for x in self.rows if x.id == delivery_id)
        self._set(delivery_id, status=status, attempts=attempts, error=error,
                  next_attempt_at=next_attempt_at if status == "pending" else None,
                  sent_at=r.sent_at or (self.clock() if status == "sent" else None))

    def deliveries_with_status(self, s, tenant_id, status, *, kind=None, user_id=None, limit=500):
        return [r for r in self.rows if str(r.tenant_id) == str(tenant_id) and r.status == status
                and (kind is None or r.kind == kind) and (user_id is None or str(r.user_id) == str(user_id))]

    def alerts_since(self, s, tenant_id, user_id, since):
        return len({r.data.get("group") for r in self.rows if str(r.tenant_id) == str(tenant_id)
                    and str(r.user_id) == str(user_id) and r.kind == "alert" and r.created_at >= since})

    # ---- log and inbox ----
    def _tenant_rows(self, s):
        return [r for r in self.rows if str(r.tenant_id) == str(s.tenant_id)]

    def list_deliveries(self, s, *, cursor=None, limit=None, status=None, kind=None, channel=None, mine=False):
        if not mine:
            self._admin(s, "read the delivery log")
        if status is not None and status not in real.STATUSES:
            raise StoreInvalidInput("bad status")
        got = [r for r in reversed(self._tenant_rows(s))
               if (not mine or str(r.user_id) == str(s.user_id)) and (status is None or r.status == status)
               and (kind is None or r.kind == kind) and (channel is None or r.channel == channel)]
        start = int(cursor) if cursor else 0
        n = limit or 50
        return Page(items=got[start:start + n], next_cursor=str(start + n) if start + n < len(got) else None)

    def inbox(self, s, *, unread_only=False, limit=50):
        got = [r for r in reversed(self._tenant_rows(s)) if str(r.user_id) == str(s.user_id) and r.channel == "in_app"
               and r.status == "sent" and (not unread_only or r.read_at is None)]
        return got[:limit]

    def mark_read(self, s, delivery_id):
        r = next((x for x in self._tenant_rows(s) if x.id == delivery_id and str(x.user_id) == str(s.user_id)), None)
        if r is None:
            raise StoreNotFound("notification not found")
        self._set(delivery_id, read_at=r.read_at or self.clock())

    def request_retry(self, s, delivery_id):
        self._admin(s, "retry a delivery")
        r = next((x for x in self._tenant_rows(s) if x.id == delivery_id), None)
        if r is None:
            raise StoreNotFound("delivery not found")
        if r.status != "failed":
            raise StoreInvalidTransition(f"only a failed delivery can be retried (this one is {r.status})")
        return self._set(delivery_id, status="pending")
