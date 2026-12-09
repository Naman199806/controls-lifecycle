"""Readiness store queries (brief 126) against a real Postgres with RLS. Skipped without a DB. Synthetic data."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import lines, machines, plants, tenant_session
from store import readiness
from store.errors import StoreNotFound


def ins(s, sql, **p):
    s.conn.execute(text(sql), {"t": s.tenant_id, **p})


@pytest.fixture
def catalog(engine):
    with engine.begin() as conn:
        mid = conn.execute(text("insert into manufacturer (name) values (:n) returning id"),
                           {"n": f"Maker {uuid.uuid4().hex[:6]}"}).scalar_one()
        return [conn.execute(text("insert into catalog_part (manufacturer_id, catalog_number) "
                                  "values (:m, :c) returning id"), {"m": mid, "c": f"1756-T{i}"}).scalar_one()
                for i in range(3)]


def a_line(s, n=2):
    tag = uuid.uuid4().hex[:6]
    ln = lines.create(s, plants.create(s, f"Plant {tag}").id, f"Line {tag}")
    return ln, [machines.create(s, ln.id, f"Machine {i}") for i in range(n)]


def test_empty_line_has_machines_but_nothing_known(a):
    with a() as s:
        ln, ms = a_line(s)
        f = readiness.line_facts(s, ln.id)
        assert f.line_name == ln.name
        assert [m.name for m in f.machines] == ["Machine 0", "Machine 1"]
        assert not f.kpi_feed and not f.steward_owner and not f.steward_backup and f.fault_months == 0
        assert all(not m.has_manual and not m.has_plc and m.parts_total == 0 and m.fault_events == 0
                   for m in f.machines)


def test_unknown_line_is_not_found(a):
    with a() as s, pytest.raises(StoreNotFound):
        readiness.line_facts(s, uuid.uuid4())


def test_facts_count_manuals_plc_parts_spares_faults_guides_kpi_stewards(a, catalog, tenants):
    t = tenants[0]
    with a() as s:
        ln, (m0, m1) = a_line(s)
        # a manual counts only once it has been read; PLC project on m0 only
        ins(s, "insert into document (tenant_id, kind, storage_path, status, machine_id) "
               "values (:t, 'manual', 'x/a.pdf', 'parsed', :m)", m=m0.id)
        ins(s, "insert into document (tenant_id, kind, storage_path, status, machine_id) "
               "values (:t, 'manual', 'x/b.pdf', 'uploaded', :m)", m=m1.id)
        ins(s, "insert into plc_version (id, tenant_id, machine_id, sha256) values (:i, :t, :m, :h)",
            i=uuid.uuid4(), m=m0.id, h="a" * 64)
        # m0: three devices, two matched, one of those stocked with a bin, the other stocked without a bin
        for i, part in enumerate([catalog[0], catalog[1], None]):
            ins(s, "insert into device (tenant_id, machine_id, catalog_part_id, raw_catalog_number, name, source) "
                   "values (:t, :m, :c, :r, :n, 'manual')", m=m0.id, c=part, r=f"RAW{i}", n=f"dev{i}")
        ins(s, "insert into storeroom_item (tenant_id, catalog_part_id, quantity, bin) values (:t, :c, 2, 'A-12')",
            c=catalog[0])
        ins(s, "insert into storeroom_item (tenant_id, catalog_part_id, quantity, bin) values (:t, :c, 3, null)",
            c=catalog[1])
        # faults on m0: two work orders in two months and one unplanned stop; a planned stop must not count
        ins(s, "insert into work_order (tenant_id, machine_id, opened_at) values (:t, :m, '2026-09-03T08:00Z')",
            m=m0.id)
        ins(s, "insert into work_order (tenant_id, machine_id, opened_on) values (:t, :m, '2026-10-05')", m=m0.id)
        for k, planned in (("u", False), ("p", True)):
            ins(s, "insert into downtime_event (tenant_id, machine_id, natural_key, started_at, ended_at, planned) "
                   "values (:t, :m, :k, '2026-10-20T10:00Z', '2026-10-20T10:30Z', :p)", m=m0.id, k=k, p=planned)
        # a released guide on m1; a draft item with no revision does not count
        for title, rev in (("Capper jam", uuid.uuid4()), ("Draft", None)):
            ins(s, "insert into library_item (id, tenant_id, scope, scope_id, line_id, machine_id, kind, title, "
                   "current_revision_id) values (:i, :t, 'machine', :m, :l, :m, 'procedure', :ti, :r)",
                i=uuid.uuid4(), m=m1.id, l=ln.id, ti=title, r=rev)
        # KPI feed and stewards
        ins(s, "insert into connection (id, tenant_id, line_id, kind, endpoint_label, status) "
               "values (:i, :t, :l, 'mes_rest', 'MES', 'on')", i=uuid.uuid4(), l=ln.id)
        ins(s, "insert into line_steward (id, tenant_id, line_id, user_id, role, display_name) "
               "values (:i, :t, :l, :u, 'owner', 'Olga')", i=uuid.uuid4(), l=ln.id, u=t.user_id)

        f = readiness.line_facts(s, ln.id)
        by = {m.machine_id: m for m in f.machines}
        a0, a1 = by[m0.id], by[m1.id]
        assert (a0.has_manual, a1.has_manual) == (True, False)
        assert (a0.has_plc, a1.has_plc) == (True, False)
        assert (a0.parts_total, a0.parts_matched, a0.parts_stocked) == (3, 2, 1)
        assert (a0.fault_events, a0.fault_months) == (3, 2)
        assert (a0.has_guide, a1.has_guide) == (False, True)
        assert f.kpi_feed and f.steward_owner and not f.steward_backup
        assert f.fault_months == 2


def test_a_draft_connection_is_not_a_feed(a):
    with a() as s:
        ln, _ = a_line(s, 1)
        ins(s, "insert into connection (id, tenant_id, line_id, kind, endpoint_label, status) "
               "values (:i, :t, :l, 'mes_rest', 'MES', 'draft')", i=uuid.uuid4(), l=ln.id)
        assert readiness.line_facts(s, ln.id).kpi_feed is False


def test_other_tenants_data_is_invisible(a, b):
    with a() as s:
        ln, _ = a_line(s, 1)
        line_id = ln.id
    with b() as s, pytest.raises(StoreNotFound):
        readiness.line_facts(s, line_id)


def test_read_only_no_writes(a):
    """The queries only SELECT: row counts are unchanged after a call."""
    with a() as s:
        ln, _ = a_line(s, 1)
        before = s.conn.execute(text("select count(*) from document")).scalar_one()
        readiness.line_facts(s, ln.id)
        assert s.conn.execute(text("select count(*) from document")).scalar_one() == before
