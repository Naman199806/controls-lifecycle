"""Alerts repository against a real Postgres with RLS. Skipped when no database is available."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from parser import Device, StoreroomItem
from store import catalog, devices, lines, machines, plants, service_session, storeroom, tenant_session
from store import alerts
from store.alerts import AlertIn
from store.errors import StoreInvalidCursor, StoreInvalidInput

SRC = "https://vendor.example/lifecycle/1756-L73"


def dev(name, cat, series="B", vendor="Rockwell Automation"):
    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=f"{cat}/{series}",
                  vendor=vendor, firmware=None, parent=None, slot=1, address=None, keying=None)


def item(cat, qty, series="B"):
    return StoreroomItem(catalog_number=cat, raw_catalog_number=f"{cat}/{series}", series=series,
                         description=None, manufacturer="Rockwell Automation", qty_on_hand=qty,
                         bin_location=None, min_qty=None, unit_cost=None)


@pytest.fixture(scope="module")
def emails(engine):
    with engine.begin() as conn:
        conn.execute(text("alter table auth.users add column if not exists email text"))
    return True


@pytest.fixture
def second_user(engine, tenants):
    """Another member of tenant A (receipts and preferences are per user)."""
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": uid})
    return lambda: tenant_session(engine, tenants[0].tenant_id, uid), uid


def installed_base(s, tag):
    p = plants.create(s, f"Alerts plant {tag}")
    ln = lines.create(s, p.id, "Line")
    m = machines.create(s, ln.id, f"Press {tag}", criticality=4)
    ds = devices.upsert_from_ingest(s, m.id, None, [dev("PLC", "1756-L73"), dev("Input", "1756-IB16")])
    room = storeroom.create(s, f"Main {tag}", plant_id=p.id)
    storeroom.replace_items(s, room.id, [item("1756-IB16", 2), item("1756-IB16", 1), item("9999-ZZ", 5)])
    return p, m, ds, room


def alert(kind="spare_zero", **kw):
    base = dict(kind=kind, subject=f"spare:{uuid.uuid4()}", title="No spare left", body="Went to 0.",
                new_value="0", old_value="2")
    base.update(kw)
    return AlertIn(**base)


def test_scan_facts_reads_confirmed_lifecycle_and_sums_spares(a, svc):
    tag = uuid.uuid4().hex[:6]
    with svc() as s:
        old = catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number="1756-L73/B",
                                       status="active_mature", source_url=SRC)
        s.conn.execute(text("update lifecycle_record set checked_on = current_date - 30 where id = :i"),
                       {"i": old.id})
        catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number="1756-L73/B",
                                 status="end_of_life", source_url=SRC)
    with a() as s:
        p, m, ds, room = installed_base(s, tag)
        facts = alerts.scan_facts(s)
    mine = {d.name: d for d in facts.devices if d.machine_id == m.id}
    assert mine["PLC"].lifecycle_status == "end_of_life" and mine["PLC"].lifecycle_source_url == SRC
    assert mine["PLC"].catalog_number == "1756-L73" and mine["PLC"].series == "B"
    assert mine["PLC"].criticality == 4 and mine["PLC"].plant_id == p.id
    assert mine["Input"].lifecycle_status is None          # no confirmed record: not guessed
    spares = {(x.catalog_number, x.series): x for x in facts.spares if x.storeroom_id == room.id}
    assert spares[("1756-IB16", "B")].quantity == 3
    assert spares[("9999-ZZ", "B")].plant_id == p.id


def test_commit_scan_state_alerts_and_read_receipts(a, second_user):
    with a() as s:
        prev = alerts.load_state(s)
        alerts.commit_scan(s, {**prev, "lifecycle:x": "active"}, [])
    with a() as s:
        assert alerts.load_state(s)["lifecycle:x"] == "active"
        made = alerts.commit_scan(s, {"lifecycle:x": "end_of_life"},
                                  [alert(), alert(kind="lifecycle_change", source_url=SRC, new_value="end_of_life")],
                                  removed=["lifecycle:gone"])
        assert [x.read for x in made] == [False, False] and all(x.id.version == 7 for x in made)
        assert alerts.load_state(s)["lifecycle:x"] == "end_of_life"
        before = alerts.unread_count(s)
        assert alerts.mark_read(s, [made[0].id, made[0].id, uuid.uuid4()]) == 1
        assert alerts.mark_read(s, [made[0].id]) == 0          # idempotent
        assert alerts.unread_count(s) == before - 1
        page = alerts.list(s, limit=500)
        assert page.items[0].id == made[1].id                    # newest first
        assert {x.id: x.read for x in page.items}[made[0].id] is True
        unread = alerts.list(s, unread_only=True, limit=500).items
        assert made[0].id not in {x.id for x in unread}
        assert all(x.kind == "lifecycle_change" for x in alerts.list(s, kind="lifecycle_change").items)
    other, _ = second_user
    with other() as s:                                           # receipts are per person
        assert made[0].id in {x.id for x in alerts.list(s, unread_only=True, limit=500).items}
        assert alerts.mark_all_read(s) >= 2 and alerts.unread_count(s) == 0
    with a() as s:
        assert alerts.unread_count(s) == before - 1


def test_list_pages_newest_first(a):
    with a() as s:
        made = alerts.commit_scan(s, {}, [alert() for _ in range(5)])
        seen, cursor = [], None
        while True:
            page = alerts.list(s, cursor=cursor, limit=2)
            seen += [x.id for x in page.items]
            cursor = page.next_cursor
            if cursor is None:
                break
        assert seen == sorted(seen, reverse=True)
        assert set(x.id for x in made) <= set(seen)
        with pytest.raises(StoreInvalidCursor):
            alerts.list(s, cursor="garbage")
        with pytest.raises(StoreInvalidInput):
            alerts.list(s, kind="nope")


def test_tenant_isolation(a, b):
    with a() as s:
        made = alerts.commit_scan(s, {"spare:iso": "3"}, [alert()])
    with b() as s:
        assert made[0].id not in {x.id for x in alerts.list(s, limit=500).items}
        assert "spare:iso" not in alerts.load_state(s)
        assert alerts.mark_read(s, [made[0].id]) == 0
        assert alerts.unread_count(s) == len(alerts.list(s, unread_only=True, limit=500).items)


def test_receipts_of_another_user_cannot_be_written(engine, tenants, a, second_user):
    _, other_uid = second_user
    with a() as s:
        made = alerts.commit_scan(s, {}, [alert()])
        with pytest.raises(Exception):
            s.conn.execute(text("insert into alert_read (alert_id, user_id, tenant_id) values (:a, :u, :t)"),
                           {"a": made[0].id, "u": other_uid, "t": s.tenant_id})


def test_lifecycle_alert_must_cite_source_in_db(a):
    with a() as s:
        with pytest.raises(Exception):
            s.conn.execute(text("insert into alert (id, tenant_id, kind, subject, title, body, new_value) "
                                "values (:i, :t, 'lifecycle_change', 's', 't', 'b', 'end_of_life')"),
                           {"i": uuid.uuid4(), "t": s.tenant_id})


def test_preferences_and_digest_recipients(svc, tenants, a, second_user, emails, engine):
    other, other_uid = second_user
    with engine.begin() as conn:
        conn.execute(text("update auth.users set email = :e where id = :u"),
                     {"e": "owner@example.test", "u": tenants[0].user_id})
    with a() as s:
        assert alerts.get_preferences(s).digest_opt_out is False
        p = alerts.set_preferences(s, digest_opt_out=True)
        assert p.digest_opt_out is True and p.updated_at is not None
        assert alerts.get_preferences(s).digest_opt_out is True
        with pytest.raises(StoreInvalidInput):
            alerts.set_preferences(s, digest_opt_out="yes")  # type: ignore[arg-type]
    with other() as s:
        assert alerts.get_preferences(s).digest_opt_out is False      # per person
        changed = s.conn.execute(text("update alert_preference set digest_opt_out = false where user_id = :u"),
                                 {"u": tenants[0].user_id}).rowcount
        assert changed == 0                                            # cannot opt someone else in or out
    with svc() as s:
        got = {r.user_id: r.email for r in alerts.digest_recipients(s, tenants[0].tenant_id)}
    assert tenants[0].user_id not in got and other_uid in got
    with a() as s:
        alerts.set_preferences(s, digest_opt_out=False)
    with svc() as s:
        got = {r.user_id: r.email for r in alerts.digest_recipients(s, tenants[0].tenant_id)}
        targets = {t.tenant_id: t for t in alerts.schedule_targets(s)}
    assert got[tenants[0].user_id] == "owner@example.test"
    assert targets[tenants[0].tenant_id].user_id == tenants[0].user_id


def test_digest_alerts_and_claim_once_per_week(a):
    since = datetime.now(timezone.utc) - timedelta(days=7)
    with a() as s:
        made = alerts.commit_scan(s, {}, [alert()])
        got = alerts.digest_alerts(s, since)
        assert made[0].id in {x.id for x in got}
        with pytest.raises(StoreInvalidInput):
            alerts.digest_alerts(s, datetime(2026, 1, 1))
        week = date(2026, 12, 7)
        assert alerts.claim_digest(s, week, len(got)) is True
        assert alerts.claim_digest(s, week, len(got)) is False
        assert alerts.claim_digest(s, week + timedelta(days=7), 0) is True
