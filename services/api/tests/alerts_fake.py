"""In-memory stand-in for store.alerts, on top of v3_harness.FakeDB (per-tenant rows).

Reuses the real dataclasses and validator, so routes and the worker see the same shapes and rules.
``confirm_lifecycle`` plays the shared catalog (confirmed records only, each with its source).
The real repository and RLS are covered by packages/store/tests/test_alerts_db.py.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import UUID

import store
import store.alerts as real
from parser import normalize_catalog_number
from store.errors import StoreInvalidCursor, StoreInvalidInput


class FakeAlerts:
    KINDS = real.KINDS
    AlertIn = real.AlertIn
    validate = staticmethod(real.validate)

    def __init__(self, db):
        self.db = db
        self.catalog: dict[tuple[str, str, str | None], tuple[str, str, date]] = {}
        self.state: dict[str, dict[str, str]] = {}
        self.alerts: list[tuple[str, real.Alert]] = []
        self.reads: set[tuple[str, str]] = set()           # (user, alert id)
        self.prefs: dict[tuple[str, str], real.Preferences] = {}
        self.members: dict[str, list[real.Recipient]] = {}
        self.digests: set[tuple[str, str, date]] = set()

    # -- test helpers --
    def confirm_lifecycle(self, vendor, catalog_number, status, source_url, checked_on=date(2026, 12, 1)):
        base, series = normalize_catalog_number(catalog_number)
        self.catalog[(vendor.casefold(), base, series)] = (status, source_url, checked_on)

    # -- scan --
    def scan_facts(self, s):
        devices = []
        for r in self.db.visible(s, "device"):
            m = self.db.get(s, "machine", r.machine_id)
            ln = self.db.get(s, "line", m.line_id)
            d = r.device
            base, series = normalize_catalog_number(d.raw_catalog_number)
            lc = (self.catalog.get(((d.vendor or "").casefold(), base, series))
                  or self.catalog.get(((d.vendor or "").casefold(), base, None)))
            devices.append(real.DeviceFact(
                id=r.id, name=d.name, machine_id=m.id, machine_name=m.name, plant_id=ln.plant_id,
                criticality=m.criticality, downtime_cost_per_hour=m.downtime_cost_per_hour,
                raw_catalog_number=d.raw_catalog_number, catalog_number=base, series=series, vendor=d.vendor or "",
                is_controller=False, lifecycle_status=lc[0] if lc else None,
                lifecycle_source_url=lc[1] if lc else None, lifecycle_checked_on=lc[2] if lc else None))
        grouped: dict = {}
        for r in self.db.visible(s, "storeroom_item"):
            room = self.db.get(s, "storeroom", r.storeroom_id)
            base, series = normalize_catalog_number(r.item.raw_catalog_number)
            g = grouped.setdefault((str(room.id), base, series), dict(
                storeroom_id=room.id, storeroom_name=room.name, plant_id=room.plant_id,
                raw_catalog_number=r.item.raw_catalog_number, catalog_number=base, series=series,
                manufacturer=r.item.manufacturer, quantity=0))
            g["quantity"] += max(0, r.item.qty_on_hand)
        return real.ScanFacts(devices=tuple(devices), spares=tuple(real.SpareFact(**g) for g in grouped.values()))

    def load_state(self, s):
        return dict(self.state.get(s.tenant_id, {}))

    def commit_scan(self, s, state, alerts, *, removed=()):
        batch = [*alerts]
        for a in batch:
            real.validate(a)
        st = self.state.setdefault(s.tenant_id, {})
        for k in removed:
            st.pop(k, None)
        st.update(state)
        out = []
        for a, new_id in zip(batch, sorted(real.uuid7() for _ in batch)):
            row = real.Alert(id=new_id, kind=a.kind, subject=a.subject, title=a.title, body=a.body,
                             old_value=a.old_value, new_value=a.new_value, catalog_number=a.catalog_number,
                             device_id=a.device_id, machine_id=a.machine_id, storeroom_id=a.storeroom_id,
                             source_url=a.source_url, source_note=a.source_note,
                             created_at=datetime.now(timezone.utc), read=False)
            self.alerts.append((s.tenant_id, row))
            out.append(row)
        return out

    # -- reading --
    def _mine(self, s):
        out = []
        for t, a in self.alerts:
            if t == s.tenant_id:
                out.append(real.Alert(**{**a.__dict__, "read": (str(s.user_id), str(a.id)) in self.reads}))
        return sorted(out, key=lambda a: a.id, reverse=True)

    def list(self, s, *, unread_only=False, kind=None, cursor=None, limit=None):  # noqa: A003
        if kind is not None and kind not in real.KINDS:
            raise StoreInvalidInput(f"unknown alert kind {kind!r}", details={"field": "kind"})
        items = [a for a in self._mine(s) if not (unread_only and a.read) and (kind is None or a.kind == kind)]
        if cursor:
            before = real._decode(cursor)
            items = [a for a in items if a.id < before]
        n = limit or 50
        nxt = real._cursor(items[n - 1].id) if len(items) > n else None
        return store.Page(items=items[:n], next_cursor=nxt)

    def unread_count(self, s):
        return sum(1 for a in self._mine(s) if not a.read)

    def mark_read(self, s, ids):
        ids = [*dict.fromkeys(str(x) for x in ids)]
        if len(ids) > real.MAX_MARK:
            raise StoreInvalidInput("too many", details={"field": "ids"})
        mine = {str(a.id) for t, a in self.alerts if t == s.tenant_id}
        n = 0
        for i in ids:
            key = (str(s.user_id), i)
            if i in mine and key not in self.reads:
                self.reads.add(key)
                n += 1
        return n

    def mark_all_read(self, s):
        return self.mark_read(s, [a.id for t, a in self.alerts if t == s.tenant_id])

    # -- preferences and digest --
    def get_preferences(self, s):
        return self.prefs.get((s.tenant_id, str(s.user_id)), real.Preferences(False, None))

    def set_preferences(self, s, *, digest_opt_out):
        if not isinstance(digest_opt_out, bool):
            raise StoreInvalidInput("digest_opt_out must be true or false", details={"field": "digest_opt_out"})
        p = real.Preferences(digest_opt_out, datetime.now(timezone.utc))
        self.prefs[(s.tenant_id, str(s.user_id))] = p
        return p

    def digest_recipients(self, s, tenant_id):
        return [r for r in self.members.get(str(tenant_id), [])
                if not self.prefs.get((str(tenant_id), str(r.user_id)), real.Preferences(False, None)).digest_opt_out]

    def digest_alerts(self, s, since, limit=real.MAX_DIGEST_ALERTS):
        return [a for a in self._mine(s) if a.created_at >= since][:limit]

    def claim_digest(self, s, week_start, alert_count):
        key = (s.tenant_id, str(s.user_id), week_start)
        if key in self.digests:
            return False
        self.digests.add(key)
        return True


def install_fake_alerts(monkeypatch, db) -> FakeAlerts:
    fake = FakeAlerts(db)
    monkeypatch.setattr(store, "alerts", fake, raising=False)
    from contextlib import contextmanager
    from v3_harness import FakeSession

    @contextmanager
    def service_session(engine):
        yield FakeSession(tenant_id="", user_id="")
    monkeypatch.setattr(store, "service_session", service_session)
    return fake


__all__ = ["FakeAlerts", "install_fake_alerts", "StoreInvalidCursor", "UUID"]
