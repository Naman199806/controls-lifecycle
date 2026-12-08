"""store.bulletins against a real Postgres with RLS (brief 108). Skipped without a database (see conftest)."""
from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text

from parser import Device
from store import bulletins as sb
from store import devices, lines, machines, plants
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def setup(s, *, oem="Krones", model=None, part=None):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"SB plant {tag}")
    ln = lines.create(s, p.id, f"Line {tag}")
    m = machines.create(s, ln.id, f"Filler {tag}", oem=oem, model=model or f"FX-{tag}")
    if part:
        devices.upsert_from_ingest(s, m.id, None, [Device(
            name="Servo", catalog_number=part, series="B", raw_catalog_number=f"{part}/B",
            vendor="Rockwell Automation", firmware="2.0", parent=None, slot=1, address=None, keying=None)])
    return m


def test_create_list_and_get(a):
    with a() as s:
        b1 = sb.create(s, sb.BulletinIn(oem="Krones", model="FX-200", title="SB-1", fault_codes=["F-214"],
                                        firmware_fix="2.1", url="https://krones.example/sb1"))
        b2 = sb.create(s, sb.BulletinIn(oem="Krones", model="FX-200", title="SB-2"), source="import")
        assert (b1.source, b1.fault_codes, b1.alert_text) == ("manual", ("F214",), "Bulletin: firmware 2.1 fixes fault F214")
        assert sb.get(s, b2.id).source == "import"
        page = sb.list(s, limit=1)
        assert page.items[0].id == b2.id and page.next_cursor
        assert sb.list(s, cursor=page.next_cursor, limit=1).items[0].id == b1.id
        with pytest.raises(StoreInvalidInput):
            sb.create(s, sb.BulletinIn(oem="Krones", model="FX-200", title="x"), source="oem")


def test_import_is_all_or_nothing(a):
    with a() as s:
        before = len(sb.list(s, limit=500).items)
        bad = sb.import_rows(s, [{"oem": "Krones", "model": "FX-1", "title": "ok"},
                                 {"oem": "Krones", "title": "no model or parts"}, "nope"])
        assert bad.created == [] and [e[0] for e in bad.errors] == [2, 3]
        assert len(sb.list(s, limit=500).items) == before
        rows = sb.parse_csv("oem,model,title,part_numbers\nKrones,FX-1,SB-9,1756-L73|1756-IB16\n")
        good = sb.import_rows(s, rows)
        assert [b.part_numbers for b in good.created] == [("1756-L73", "1756-IB16")] and good.errors == []


def test_match_by_model_and_part_once_then_decide(a):
    with a() as s:
        part = f"2198-H{uuid.uuid4().hex[:4].upper()}"
        m1 = setup(s, model="FX-777")
        m2 = setup(s, oem="Other", part=part)
        sb.create(s, sb.BulletinIn(oem="krones", model=" fx-777", title="SB-12", firmware_fix="2.1",
                                   fault_codes=["F214"], severity="urgent"))
        sb.create(s, sb.BulletinIn(oem="Rockwell Automation", title="Drive", part_numbers=[f"{part}/A"]))
        run = sb.run_match(s)
        mine = {(str(x.machine_id), x.matched_on) for x in run.created}
        assert {(str(m1.id), "model"), (str(m2.id), "part")} <= mine
        assert all((str(x.machine_id), x.matched_on) not in mine for x in sb.run_match(s).created)   # once
        got = sb.for_machine(s, m1.id)
        assert [x.alert_text for x in got] == ["Bulletin: firmware 2.1 fixes fault F214"]
        assert [x.bulletin.title for x in sb.for_machine(s, m1.id, fault_code="f 214")] == ["SB-12"]
        assert sb.for_machine(s, m1.id, fault_code="E-1") == []
        part_hit = sb.for_machine(s, m2.id)[0]
        assert part_hit.catalog_number == part and part_hit.device_id is not None
        done = sb.decide(s, got[0].id, "acknowledged")
        assert done.status == "acknowledged" and done.decided_at is not None
        assert sb.for_machine(s, m1.id) == [] and len(sb.for_machine(s, m1.id, status=None)) == 1
        with pytest.raises(StoreInvalidTransition):
            sb.decide(s, got[0].id, "dismissed")
        with pytest.raises(StoreInvalidInput):
            sb.decide(s, part_hit.id, "open")


def test_rls_keeps_bulletins_and_alerts_per_company(a, b):
    with a() as s:
        m = setup(s, model="FX-RLS")
        bul = sb.create(s, sb.BulletinIn(oem="Krones", model="FX-RLS", title="Private SB"))
        match = [x for x in sb.run_match(s).created if x.machine_id == m.id][0]
    with b() as s:
        assert all(x.id != bul.id for x in sb.list(s, limit=500).items)
        assert all(x.id != match.id for x in sb.list_matches(s, status=None, limit=500).items)
        with pytest.raises(StoreNotFound):
            sb.get(s, bul.id)
        with pytest.raises(StoreNotFound):
            sb.decide(s, match.id, "dismissed")
        with pytest.raises(StoreNotFound):
            sb.for_machine(s, m.id)
        other = setup(s, model="FX-RLS")
        assert all(x.bulletin.id != bul.id for x in sb.run_match(s).created)     # A's bulletin never matches B
        with pytest.raises(Exception):                                              # composite FK: tenant + bulletin
            s.conn.execute(text("insert into bulletin_match (id, tenant_id, bulletin_id, machine_id, matched_on, "
                                "alert_text) values (:i, :t, :b, :m, 'model', 'x')"),
                           {"i": uuid.uuid4(), "t": s.tenant_id, "b": bul.id, "m": other.id})


def test_sync_copies_published_oem_bulletins_for_my_models(a, svc):
    tag = uuid.uuid4().hex[:6]
    oem_name = f"Krones {tag}"
    with svc() as s:
        org, prod, pub, draft = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        s.conn.execute(text("insert into oem_org (id, name, status) values (:o, :n, 'active')"), {"o": org, "n": oem_name})
        s.conn.execute(text("insert into oem_product (id, oem_org_id, model) values (:p, :o, 'FX-900')"),
                       {"p": prod, "o": org})
        for pid, status in ((pub, "published"), (draft, "draft")):
            s.conn.execute(text("insert into oem_publication (id, oem_org_id, product_id, kind, title, status, severity, "
                                "published_at) values (:i, :o, :p, 'service_bulletin', 'SB-30 servo', :st, 'urgent', "
                                "case when :st = 'published' then now() end)"),
                           {"i": pid, "o": org, "p": prod, "st": status})
            s.conn.execute(text("insert into oem_publication_version (id, oem_org_id, publication_id, version, body) "
                                "values (:v, :o, :i, 1, cast(:b as jsonb))"),
                           {"v": uuid.uuid4(), "o": org, "i": pid, "b": json.dumps({
                               "summary": "Servo firmware 2.1 fixes fault F214 at start-up.",
                               "url": "https://krones.example/sb30"})})
    with a() as s:
        m = setup(s, oem=oem_name, model="fx-900")
        assert sb.sync_from_oem(s) == 1 and sb.sync_from_oem(s) == 0              # once; unchanged: nothing
        copies = [x for x in sb.list(s, limit=500).items if x.oem_publication_id == pub]
        assert len(copies) == 1
        c = copies[0]
        assert (c.source, c.severity, c.firmware_fix, c.fault_codes) == ("oem", "urgent", "2.1", ("F214",))
        assert all(x.oem_publication_id != draft for x in sb.list(s, limit=500).items)
        run = sb.run_match(s)
        assert any(x.machine_id == m.id and x.alert_text == "Bulletin: firmware 2.1 fixes fault F214"
                   for x in run.created)
