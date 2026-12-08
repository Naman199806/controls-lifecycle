"""Floor app store (brief 110) against a real Postgres with RLS: labels, card, offline log sync. Skipped without a DB."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from parser import Device
from parser.inventory.storeroom import StoreroomItem
from store import devices, incidents, lines, machines, plants, sops, storeroom
from store import machine_tags as mt
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

NOW = datetime(2026, 12, 8, 9, 30, tzinfo=timezone.utc)


def a_line(s, n=2):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Floor plant {tag}")
    ln = lines.create(s, p.id, f"Line {tag}")
    ms = [machines.create(s, ln.id, name) for name in ["Press 2", "Conveyor 1", "Welder 3"][:n]]
    return p, ln, ms


def log(machine_id, **kw):
    return mt.LogIn(**{"client_id": uuid.uuid4(), "machine_id": machine_id, "logged_at": NOW, **kw})


def test_print_issues_one_live_tag_per_machine_sorted_by_name(a):
    with a() as s:
        _, ln, ms = a_line(s, 3)
        first = mt.print_line(s, ln.id)
        assert [t.machine_name for t in first] == ["Conveyor 1", "Press 2", "Welder 3"]
        assert all(t.printed_at is not None and not t.revoked for t in first)
        assert len({t.token for t in first}) == 3
        again = mt.print_line(s, ln.id)                    # reprint: same tokens, newer printed_at
        assert [t.token for t in again] == [t.token for t in first]
        assert all(b.printed_at >= f.printed_at for f, b in zip(first, again))
        assert [t.id for t in mt.list_for_line(s, ln.id)] == [t.id for t in again]


def test_resolve_and_revoke_then_reprint_gives_a_new_token(a):
    with a() as s:
        p, ln, ms = a_line(s, 1)
        t = mt.print_line(s, ln.id)[0]
        r = mt.resolve(s, t.token)
        assert (r.machine_id, r.machine_name, r.line_id, r.plant_id, r.tag_id) == (ms[0].id, "Press 2", ln.id, p.id, t.id)
        gone = mt.revoke(s, t.id)
        assert gone.revoked and gone.revoked_at is not None
        with pytest.raises(StoreNotFound) as e:
            mt.resolve(s, t.token)
        assert e.value.details.get("reason") == "revoked"
        with pytest.raises(StoreInvalidTransition):
            mt.revoke(s, t.id)
        new = mt.print_line(s, ln.id)[0]
        assert new.token != t.token and new.machine_id == ms[0].id
        assert mt.resolve(s, new.token).tag_id == new.id
        one = mt.reissue(s, ms[0].id)                       # revoke + new tag for one machine
        assert one.token != new.token
        with pytest.raises(StoreNotFound):
            mt.resolve(s, new.token)
        with pytest.raises(StoreNotFound):
            mt.resolve(s, "not-a-real-token-at-all-xx")
        with pytest.raises(StoreNotFound):
            mt.resolve(s, "bad token!")


def test_tags_and_logs_are_tenant_isolated(a, b):
    with a() as s:
        _, ln, ms = a_line(s, 1)
        t = mt.print_line(s, ln.id)[0]
        r = mt.record_logs(s, [log(ms[0].id, note="A only")])
        log_id = r.accepted[0].id
    with b() as s:
        with pytest.raises(StoreNotFound):
            mt.resolve(s, t.token)
        with pytest.raises(StoreNotFound):
            mt.print_line(s, ln.id)
        with pytest.raises(StoreNotFound):
            mt.revoke(s, t.id)
        with pytest.raises(StoreNotFound):
            mt.card(s, ms[0].id)
        with pytest.raises(StoreNotFound):
            mt.record_logs(s, [log(ms[0].id, note="B writes to A's machine")])
        assert s.conn.execute(text("select count(*) from machine_tag")).scalar_one() == 0
        assert s.conn.execute(text("select count(*) from floor_log where id = :i"), {"i": log_id}).scalar_one() == 0
        assert mt.stock_proposals(s).items == []


def test_rls_blocks_a_direct_insert_for_another_tenant(a, b, tenants):
    with a() as s:
        _, _, ms = a_line(s, 1)
    with b() as s:
        with pytest.raises(Exception):
            s.conn.execute(text("insert into machine_tag (id, tenant_id, machine_id, token) values (:i, :t, :m, :k)"),
                           {"i": uuid.uuid4(), "t": tenants[0].tenant_id, "m": ms[0].id, "k": mt.new_token()})


def test_card_has_faults_fixes_spares_sops_and_logs(a):
    with a() as s:
        p, ln, ms = a_line(s, 2)
        m = ms[0]
        devices.upsert_from_ingest(s, m.id, None, [
            Device(name="Out card", catalog_number="1756-OB16E", series="B", raw_catalog_number="1756-OB16E/B",
                   vendor="Rockwell Automation", firmware=None, parent=None, slot=3, address=None, keying=None),
            Device(name="Out card 2", catalog_number="1756-OB16E", series="B", raw_catalog_number="1756-OB16E/B",
                   vendor="Rockwell Automation", firmware=None, parent=None, slot=4, address=None, keying=None),
            Device(name="Drive", catalog_number="25B-D010N104", series=None, raw_catalog_number="25B-D010N104",
                   vendor="Rockwell Automation", firmware=None, parent=None, slot=None, address=None, keying=None),
        ], source="manual")
        room = storeroom.create(s, "Main stores", p.id)
        storeroom.replace_items(s, room.id, [StoreroomItem(
            catalog_number="1756-OB16E", raw_catalog_number="1756-OB16E/B", series="B", description=None,
            manufacturer="Rockwell Automation", qty_on_hand=3, bin_location="A-12", min_qty=1, unit_cost=None)])
        open_ = incidents.create(s, incidents.IncidentIn(title="Press stops on E-stop fault", machine_id=m.id,
                                                         fault_code="F12", started_at=NOW - timedelta(hours=1)))
        fixed = []
        for i in range(4):
            x = incidents.create(s, incidents.IncidentIn(title=f"Old fault {i}", machine_id=m.id,
                                                         started_at=NOW - timedelta(days=10 - i)))
            incidents.set_status(s, x.id, "resolved", fix_text=f"Fix {i}")
            fixed.append(x)
        incidents.create(s, incidents.IncidentIn(title="Other machine", machine_id=ms[1].id, started_at=NOW))
        sop = sops.create(s, sops.SopIn(line_id=ln.id, kind="sop", title="Change the output card", machine_id=m.id))
        sops.set_status(s, sop.id, "in_review")
        sops.set_status(s, sop.id, "approved")
        sops.create(s, sops.SopIn(line_id=ln.id, kind="opl", title="Draft only", machine_id=m.id))
        mt.record_logs(s, [log(m.id, note="Checked the guard switch", minutes=15)])

        c = mt.card(s, m.id)
        assert (c.machine.id, c.machine.name, c.machine.line_name, c.machine.plant_name) == (m.id, "Press 2", ln.name, p.name)
        assert [f.id for f in c.open_faults] == [open_.id] and c.open_faults[0].fault_code == "F12"
        assert [f.fix for f in c.fixes] == ["Fix 3", "Fix 2", "Fix 1"]           # last three, newest first
        by_part = {sp.catalog_number: sp for sp in c.spares}
        assert by_part["1756-OB16E"].installed == 2 and by_part["1756-OB16E"].on_shelf == 3
        assert by_part["1756-OB16E"].locations[0] == ("Main stores", "A-12")
        assert by_part["25B-D010N104"].on_shelf == 0
        assert [x.title for x in c.sops] == ["Change the output card"]
        assert [x.note for x in c.recent_logs] == ["Checked the guard switch"]
        with pytest.raises(StoreNotFound):
            mt.card(s, uuid.uuid4())


def test_sync_is_idempotent_and_keeps_conflicts_as_two_entries(a):
    with a() as s:
        _, _, ms = a_line(s, 1)
        m = ms[0]
        first = log(m.id, note="Replaced the sensor", minutes=30,
                    parts_used=[{"catalog_number": "872C-D3NP12-D4", "quantity": 1}])
        other = log(m.id, voice_text="Belt tension was low, adjusted it")
        r = mt.record_logs(s, [first, other])
        assert len(r.accepted) == 2 and r.duplicates == [] and r.conflicts == []
        a1 = next(x for x in r.accepted if x.client_id == first.client_id)
        assert a1.stock_status == "proposed" and a1.parts_used[0]["catalog_number"] == "872C-D3NP12-D4"

        again = mt.record_logs(s, [first, other])                 # retry after a lost response
        assert again.accepted == [] and sorted(again.duplicates) == sorted([first.client_id, other.client_id])

        edited = mt.LogIn(**{**first.__dict__, "note": "Replaced the sensor and the cable"})
        c = mt.record_logs(s, [edited])
        assert c.accepted == [] and len(c.conflicts) == 1
        kept = c.conflicts[0]
        assert kept.conflict_of == a1.id and kept.note == "Replaced the sensor and the cable"
        assert mt.record_logs(s, [edited]).duplicates == [edited.client_id]   # the conflict copy is not stored twice
        logs = mt.list_logs(s, m.id)
        assert sorted(x.note or "" for x in logs if x.client_id == first.client_id) == [
            "Replaced the sensor", "Replaced the sensor and the cable"]          # nothing overwritten

        with pytest.raises(StoreInvalidInput):
            mt.record_logs(s, [log(m.id)])                                     # no content
        with pytest.raises(StoreInvalidInput):
            mt.record_logs(s, [log(m.id, note="x")] * (mt.MAX_BATCH + 1))


def test_parts_used_propose_a_stock_change_for_review(a):
    with a() as s:
        _, _, ms = a_line(s, 1)
        r = mt.record_logs(s, [log(ms[0].id, parts_used=[{"catalog_number": "1756-OB16E/B", "quantity": 2}]),
                               log(ms[0].id, note="No parts")])
        with_parts = next(x for x in r.accepted if x.parts_used)
        no_parts = next(x for x in r.accepted if not x.parts_used)
        assert no_parts.stock_status == "none"
        page = mt.stock_proposals(s)
        assert with_parts.id in [x.id for x in page.items] and no_parts.id not in [x.id for x in page.items]
        done = mt.decide_stock(s, with_parts.id, "accepted", note="Counted on the shelf")
        assert done.stock_status == "accepted" and done.stock_decided_at is not None
        assert with_parts.id not in [x.id for x in mt.stock_proposals(s).items]
        with pytest.raises(StoreInvalidTransition):
            mt.decide_stock(s, with_parts.id, "rejected")
        with pytest.raises(StoreInvalidTransition):
            mt.decide_stock(s, no_parts.id, "accepted")
        with pytest.raises(StoreInvalidInput):
            mt.decide_stock(s, with_parts.id, "maybe")
        # Nothing in the storeroom changed: proposals decrement nothing.
        assert s.conn.execute(text("select count(*) from storeroom_item where quantity < 0")).scalar_one() == 0
