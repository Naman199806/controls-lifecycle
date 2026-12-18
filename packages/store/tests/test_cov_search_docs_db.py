"""Coverage for store.search_docs and store.search_index over a real Postgres: what search finds, who is hidden, and
that another company never sees these rows (RLS). Synthetic data only."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import (catalog, line_book, lines, machines, org, plants, search_docs, search_index, service_session, sops,
                   tickets)

CSV = ("WONUM,DESCRIPTION,ASSETNUM,WORKTYPE,REPORTDATE,ACTFINISH,FAILURECODE\n"
       "{p}-1,Bottle jam infeed,{m},CM,2026-12-06 07:10,2026-12-06 08:45,F201\n"
       "{p}-2,Carton jam,{m},CM,2026-12-14 03:15,,CP31\n")


def tag() -> str:
    return uuid.uuid4().hex[:6]


def world(s, t=None):
    t = t or tag()
    p = plants.create(s, f"Search plant {t}")
    ln = lines.create(s, p.id, f"Search line {t}")
    m = machines.create(s, ln.id, f"Search filler {t}")
    return p, ln, m


# ---- search_docs ---------------------------------------------------------------------------------------------------

def test_sops_tickets_and_book_text_are_found_and_other_company_sees_none(a, b):
    t = tag()
    with a() as s:
        p, ln, m = world(s, t)
        sop = sops.create(s, sops.SopIn(ln.id, "sop", f"Clear jam {t}", machine_id=m.id))
        by = (s.user_id, "Ada")
        tk = tickets.create(s, p.id, title=f"Replace belt {t}", by=by, owner=by)
        page = line_book.create_free_page(s, p.id, f"Handover {t}", by, sections=("notes",))
        sec = s.conn.execute(text("select id from book_section where page_id = :p"), {"p": page}).scalar_one()
        line_book.save_general(s, sec, {"text": "Check the   guard\nbefore start " * 30}, by)
        got_sops = search_docs.sops(s)
        assert any(x["id"] == sop.id and x["line"] == ln.name and x["plant_id"] == p.id for x in got_sops)
        assert any(x["id"] == tk["id"] and x["number"] == tk["number"] for x in search_docs.tickets(s))
        book = [x for x in search_docs.book_text(s) if x["page_id"] == page]
        assert len(book) == 1 and len(book[0]["text"]) <= search_docs.SNIPPET and "\n" not in book[0]["text"]
        assert book[0]["text"].startswith("Check the guard before start")
    with b() as s:
        assert all(x["id"] != sop.id for x in search_docs.sops(s))
        assert all(x["id"] != tk["id"] for x in search_docs.tickets(s))
        assert all(x["page_id"] != page for x in search_docs.book_text(s))


def test_people_lists_only_seats_the_caller_may_see(a, b):
    with a() as s:
        me = str(s.user_id)
        org.create_position(s, title=f"Controls lead {tag()}", user_id=me, name="Ada Admin")
        vacant = org.create_position(s, title=f"Vacant seat {tag()}")
        everyone = search_docs.people(s, None)
        assert any(x["id"] == me and x["name"] == "Ada Admin" for x in everyone)
        assert all(set(x) == {"id", "name", "role", "plant_id"} for x in everyone)
        assert all(x["id"] != vacant for x in everyone)               # no person on the seat: not listed
        assert [x["id"] for x in search_docs.people(s, [])] == []     # sees nobody
        only_me = search_docs.people(s, [me])
        assert only_me and {x["id"] for x in only_me} == {me}
    with b() as s:
        assert all(x["id"] != me for x in search_docs.people(s, None))


def test_part_card_stock_used_and_cited_alternates_only(a, b, svc):
    t = tag()
    num = f"1756-T{t.upper()}"
    with svc() as sv:
        old = catalog.ensure_part(sv, "Rockwell Automation", num)
        new = catalog.ensure_part(sv, "Rockwell Automation", f"1756-N{t.upper()}")
        other = catalog.ensure_part(sv, "Rockwell Automation", f"1756-O{t.upper()}")
        catalog.link_successor(sv, from_part_id=old, to_part_id=new, kind="drop_in", source_url="https://example.test/n")
        sv.conn.execute(text("insert into successor_link (from_part_id, to_part_id, kind, source_url) values (:f, :t, 'drop_in', '')"),
                        {"f": old, "t": other})
    with a() as s:
        p, ln, m = world(s, t)
        s.conn.execute(text("insert into spare_stock (id, tenant_id, plant_id, raw_catalog_number, catalog_number, on_hand, min_qty, bin) "
                            "values (:i, :t, :p, :c, :c, 3, 1, 'B-7')"), {"i": uuid.uuid4(), "t": s.tenant_id, "p": p.id, "c": num})
        s.conn.execute(text("insert into machine_part (id, tenant_id, machine_id, raw_catalog_number, catalog_number, qty_installed, critical) "
                            "values (:i, :t, :m, :c, :c, 2, true)"), {"i": uuid.uuid4(), "t": s.tenant_id, "m": m.id, "c": num})
        card = search_docs.part_card(s, num.lower().replace("-", " "))
        assert card["stock"][0]["on_hand"] == 3 and card["stock"][0]["bin"] == "B-7" and card["stock"][0]["plant"] == p.name
        assert card["used"][0]["machine_id"] == m.id and card["used"][0]["critical"] is True and card["used"][0]["qty"] == 2
        assert [x["source_url"] for x in card["alternates"]] == ["https://example.test/n"]    # the uncited link is never shown
    with b() as s:
        empty = search_docs.part_card(s, num)
        assert empty["stock"] == [] and empty["used"] == []
    with a() as s:
        assert search_docs.part_card(s, "NOPE-0")["stock"] == []


# ---- search_index --------------------------------------------------------------------------------------------------

def test_empty_machine_lists_short_circuit(a):
    with a() as s:
        assert search_index.devices_for_machines(s, []) == []
        assert search_index.alarms_for_machines(s, []) == {}
        assert search_index.open_orders_for_machines(s, []) == []


def test_plant_devices_alarms_and_orders_read_in_one_go_and_stay_in_the_tenant(a, b):
    from parser import Device

    from store import devices, work_orders
    from store.errors import StoreNotFound

    t = tag()
    with a() as s:
        p, ln, m = world(s, t)
        devices.upsert_from_ingest(s, m.id, None, [Device("CPU", "1756-L83E", None, "1756-L83E", "Rockwell Automation", "33.1",
                                                         None, 0, None, None, False, True)], source="manual")
        for n in ("12", "2"):
            s.conn.execute(text("insert into alarm_map (id, tenant_id, machine_id, alarm_number, alarm_text, fault_code, source_file, "
                                "source_format) values (:i, :t, :m, :n, 'Jam', :n, 'f.xml', 'generic')"),
                           {"i": uuid.uuid4(), "t": s.tenant_id, "m": m.id, "n": n})
        got = search_index.alarms_for_machines(s, [m.id])
        assert [r.alarm_number for r in got[m.id]] == ["2", "12"]            # numeric order, not text order
        work_orders.import_csv(s, CSV.format(p=f"WO-{t}", m=m.name).encode(), "e.csv")
        open_ids = {o.external_id for o in search_index.open_orders_for_machines(s, [m.id])}
        assert open_ids <= {f"WO-{t}-2"}                                      # a closed order is never listed
        assert [d.device.name for d in search_index.plant_devices(s, p.id).items] == ["CPU"]
        assert [d.device.name for d in search_index.devices_for_machines(s, [m.id])] == ["CPU"]
    with b() as s:
        assert search_index.alarms_for_machines(s, [m.id]) == {}
        assert search_index.open_orders_for_machines(s, [m.id]) == []
        assert search_index.devices_for_machines(s, [m.id]) == []
        with pytest.raises(StoreNotFound):
            search_index.plant_devices(s, p.id)


def test_people_stops_at_the_cap(a, monkeypatch):
    with a() as s:
        org.create_position(s, title=f"Seat {tag()}", user_id=str(s.user_id), name="Cap Person")
        monkeypatch.setattr(search_docs, "CAP_PEOPLE", 1)
        assert len(search_docs.people(s, None)) == 1
