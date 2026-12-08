"""MES imports and KPI reads (brief 75) against a real Postgres with RLS. Skipped when no database."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from parser.mes import import_mes
from store import StoreNotFound, kpis, lines, machines, plants

FIX = Path(__file__).resolve().parents[2] / "parser" / "tests" / "fixtures"
UTC = timezone.utc


def _tenant(engine, name):
    from store import tenant_session

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return lambda: tenant_session(engine, tid, uid)


@pytest.fixture
def a(engine):
    return _tenant(engine, "KPI A")


@pytest.fixture
def b(engine):
    return _tenant(engine, "KPI B")


@pytest.fixture
def line(a):
    with a() as s:
        ln = lines.create(s, plants.create(s, "Plant 1").id, "Filler line 1")
        filler = machines.create(s, ln.id, "Filler PLC cell")
        press = machines.create(s, ln.id, "Cap press")
        s.conn.execute(text("update machine set external_id = 'CAP-PRESS-01' where id = :id"), {"id": press.id})
    return {"line": ln.id, "filler": filler.id, "press": press.id}


def test_downtime_import_matches_and_stores_with_provenance(a, line):
    with a() as s:
        imp = kpis.save_import(s, "downtime.csv", import_mes(FIX / "mes_downtime_generic.csv"))
        assert (imp.kind, imp.file_type, imp.total_rows, imp.imported_rows, imp.rejected_rows) == \
            ("downtime", "csv", 7, 4, 3)
        assert imp.matched_rows == 3 and imp.id.version == 7
        assert {r["row"] for r in imp.rejected} == {5, 6, 8}
        assert [u["machine_ref"] for u in imp.unmatched] == ["Bakery oven"]
        assert kpis.get_import(s, imp.id).matched_rows == 3

        evs = kpis.events_for_line(s, line["line"], datetime(2026, 11, 30, tzinfo=UTC),
                                   datetime(2026, 12, 1, tzinfo=UTC))
        assert len(evs) == 3
        jam = evs[0]
        assert (jam.machine_id, jam.machine_name, jam.reason_code, jam.planned) == \
            (line["filler"], "Filler PLC cell", "JAM", False)
        assert (jam.source_file, jam.source_row) == ("downtime.csv", 2)
        press = [e for e in evs if e.machine_id == line["press"]]
        assert press and press[0].match_method == "external_id"


def test_reimport_updates_instead_of_duplicating(a, line):
    with a() as s:
        kpis.save_import(s, "d.csv", import_mes(FIX / "mes_downtime_generic.csv"))
        kpis.save_import(s, "d.csv", import_mes(FIX / "mes_downtime_generic.csv"))
        n = s.conn.execute(text("select count(*) from downtime_event")).scalar_one()
        assert n == 4


def test_production_import_and_window_reads(a, line):
    with a() as s:
        imp = kpis.import_file(s, (FIX / "mes_production_generic.csv").read_bytes(), "counts.csv")
        assert (imp.kind, imp.imported_rows, imp.rejected_rows, imp.matched_rows) == ("production", 3, 2, 3)
        runs = kpis.runs_for_line(s, line["line"], datetime(2026, 11, 30, tzinfo=UTC),
                                  datetime(2026, 12, 1, tzinfo=UTC))
        assert [r.shift for r in runs] == ["A", "B", "C"]
        assert (runs[0].good, runs[0].scrap, runs[0].ideal_cycle_seconds) == (7600, 150, 3.0)
        assert runs[0].line_id == line["line"] and runs[0].machine_id is None
        assert kpis.runs_for_line(s, line["line"], datetime(2026, 12, 2, tzinfo=UTC),
                                  datetime(2026, 12, 3, tzinfo=UTC)) == []
        everything = kpis.runs_between(s, datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 31, tzinfo=UTC))
        assert len(everything) == 3
        assert kpis.line_names(s, [line["line"]]) == {line["line"]: "Filler line 1"}
        assert kpis.machine_names(s, [line["filler"]]) == {line["filler"]: "Filler PLC cell"}


def test_rls_hides_other_tenants(a, b, line):
    with a() as s:
        imp = kpis.save_import(s, "d.csv", import_mes(FIX / "mes_downtime_generic.csv"))
    with b() as s:
        with pytest.raises(StoreNotFound):
            kpis.get_import(s, imp.id)
        with pytest.raises(StoreNotFound):
            kpis.events_for_line(s, line["line"], datetime(2026, 11, 1, tzinfo=UTC),
                                 datetime(2026, 12, 31, tzinfo=UTC))
        assert kpis.events_between(s, datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 31, tzinfo=UTC)) == []
        for table in ("mes_import", "production_run", "downtime_event"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
        # b's own import cannot match a's machines
        imp_b = kpis.save_import(s, "d.csv", import_mes(FIX / "mes_downtime_generic.csv"))
        assert imp_b.matched_rows == 0
