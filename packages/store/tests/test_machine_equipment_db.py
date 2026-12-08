"""Brief 70: machines carry category / oem / model, can be updated, and the risk refresh can read a whole
machine's own lifecycle part, its confirmed key spare parts and its failure work orders.

Real Postgres with RLS (STORE_TEST_DATABASE_URL or a testcontainer); skipped when none is available.
Synthetic data only.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from store import EvidenceIn, catalog, documents, extractions, lines, machines, plants, risk_scores, work_orders
from store.errors import StoreInvalidInput, StoreNotFound

GA37_SRC = "https://vendor.example/compressors/ga37"
FILTER_SRC = "https://vendor.example/parts/1613-6105-00"


def _line(s, tag):
    p = plants.create(s, f"Equipment plant {tag}")
    return lines.create(s, p.id, "Utilities")


def test_create_get_list_carry_category_oem_model(a):
    tag = uuid.uuid4().hex[:6]
    with a() as s:
        ln = _line(s, tag)
        m = machines.create(s, ln.id, f"Air compressor {tag}", criticality=5, category="Compressor",
                            oem="  Atlas Copco ", model=" GA37 ")
        plain = machines.create(s, ln.id, f"Cell {tag}")
        assert (m.category, m.oem, m.model) == ("compressor", "Atlas Copco", "GA37")
        assert (plain.category, plain.oem, plain.model) == ("other", None, None)
        got = machines.get(s, m.id)
        assert (got.category, got.oem, got.model) == ("compressor", "Atlas Copco", "GA37")
        listed = {x.id: x for x in machines.list(s, line_id=ln.id).items}
        assert listed[m.id].model == "GA37" and listed[plain.id].oem is None


def test_update_changes_only_the_named_fields(a):
    tag = uuid.uuid4().hex[:6]
    with a() as s:
        ln = _line(s, tag)
        m = machines.create(s, ln.id, f"CNC {tag}", criticality=3, downtime_cost_per_hour=Decimal("900"))
        u = machines.update(s, m.id, category="cnc_machine", oem="Haas Automation", model="VF-2")
        assert (u.name, u.criticality, u.downtime_cost_per_hour) == (m.name, 3, Decimal("900"))
        assert (u.category, u.oem, u.model) == ("cnc_machine", "Haas Automation", "VF-2")
        u2 = machines.update(s, m.id, name="CNC mill 1", criticality=4, oem=None, model=None)
        assert (u2.name, u2.criticality, u2.oem, u2.model, u2.category) == ("CNC mill 1", 4, None, None, "cnc_machine")
        assert machines.update(s, m.id) == u2   # nothing named: unchanged


def test_update_validates(a):
    with a() as s:
        m = machines.create(s, _line(s, uuid.uuid4().hex[:6]).id, "M")
        with pytest.raises(StoreInvalidInput):
            machines.update(s, m.id, category="spaceship")
        with pytest.raises(StoreInvalidInput):
            machines.update(s, m.id, name="  ")
        with pytest.raises(StoreInvalidInput):
            machines.update(s, m.id, category=None)
        with pytest.raises(StoreInvalidInput):
            machines.update(s, m.id, model="x" * 201)


def test_update_other_tenant_is_not_found(a, b):
    with a() as s:
        m = machines.create(s, _line(s, uuid.uuid4().hex[:6]).id, "Mine")
    with b() as s:
        with pytest.raises(StoreNotFound):
            machines.update(s, m.id, oem="Atlas Copco")
    with a() as s:
        assert machines.get(s, m.id).oem is None


def test_equipment_part_needs_category_equipment(a, svc):
    model = f"GA37-{uuid.uuid4().hex[:4].upper()}"
    with svc() as v:
        catalog.record_equipment_lifecycle(v, manufacturer="Atlas Copco", model=model, status="end_of_life",
                                           source_url=GA37_SRC)
        catalog.ensure_part(v, "Atlas Copco", f"{model}-MODULE", category="io")
    with a() as s:
        part = risk_scores.equipment_part(s, "atlas copco", model.lower())
        assert part is not None and part.model == model and part.manufacturer == "Atlas Copco"
        assert catalog.latest_lifecycle(s, [part.id])[part.id].source_url == GA37_SRC
        assert risk_scores.equipment_part(s, "Atlas Copco", f"{model}-MODULE") is None   # not equipment
        assert risk_scores.equipment_part(s, "Other Vendor", model) is None
        assert risk_scores.equipment_part(s, None, model) is None
        assert risk_scores.equipment_part(s, "Atlas Copco", "") is None


def _propose(s, m, doc, pn, **payload):
    return extractions.propose(
        s, source_kind="manual_pdf", target_table="machine_spare_part", source_document_id=doc.id,
        payload={"machine_id": str(m.id), "part_number": pn, "catalog_number": pn, "series": None, "page": 4,
                 "origin": "rule", **payload},
        confidence=0.95, model=None,
        evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": 4, "line": 2}, f"1  {pn}")])


def test_key_parts_are_confirmed_manual_rows_once_per_part(a, b, svc):
    tag = uuid.uuid4().hex[:6].upper()
    with a() as s:
        m = machines.create(s, _line(s, tag).id, f"Compressor {tag}", category="compressor")
        doc = documents.create(s, "manual", "ga37.pdf", uuid.uuid4().hex * 2, 100, f"ref-{uuid.uuid4().hex}")
        x1 = _propose(s, m, doc, f"F-{tag}", description="Air filter element")
        x2 = _propose(s, m, doc, f"F-{tag}", description="Air filter element (again)")
        x3 = _propose(s, m, doc, f"V-{tag}", description="Minimum pressure valve")
        _propose(s, m, doc, f"P-{tag}")                    # still proposed: not a key part yet
    with svc() as v:
        filt = catalog.ensure_part(v, "Atlas Copco", f"F-{tag}", category="consumable", description="Filter")
        valve = catalog.ensure_part(v, "Atlas Copco", f"V-{tag}", category="pneumatic")
        catalog.record_lifecycle(v, manufacturer="Atlas Copco", catalog_number=f"F-{tag}", status="discontinued",
                                 source_url=FILTER_SRC)
    with a() as s:
        for x, part in ((x1, filt), (x2, filt), (x3, valve)):
            extractions.confirm(s, x.id, s.user_id, target_id=part)
        got = risk_scores.key_parts(s, m.id)
        assert [(k.catalog_part_id, k.catalog_number, k.manufacturer) for k in got] == sorted(
            [(filt, f"F-{tag}", "Atlas Copco"), (valve, f"V-{tag}", "Atlas Copco")], key=lambda t: t[1])
        assert {k.catalog_number: k.description for k in got}[f"V-{tag}"] == "Minimum pressure valve"
    with b() as s:
        with pytest.raises(StoreNotFound):
            risk_scores.key_parts(s, m.id)


WO_CSV = """Ticket,Opened,Machine,Kind,Minutes down
{t}-1,2026-06-01,Compressor {t},repair,240
{t}-2,2026-07-01,Compressor {t},preventive,60
{t}-3,2026-08-01,Boiler feed pump,repair,10
"""
WO_MAP = {"external_id": "Ticket", "opened_at": "Opened", "asset_ref": "Machine", "type": "Kind",
          "downtime_minutes": "Minutes down"}


def test_machine_history_reads_work_orders_of_the_machine(a, b):
    tag = uuid.uuid4().hex[:6].upper()
    with a() as s:
        m = machines.create(s, _line(s, tag).id, f"Compressor {tag}", category="compressor")
        work_orders.import_csv(s, WO_CSV.format(t=tag).encode(), "cmms.csv", column_map=WO_MAP)
        got = risk_scores.machine_history(s, m.id)
        assert [o.external_id for o in got] == [f"{tag}-1", f"{tag}-2"]
        assert [o.is_failure for o in got] == [True, False] and got[0].source_file == "cmms.csv"
    with b() as s:
        with pytest.raises(StoreNotFound):
            risk_scores.machine_history(s, m.id)
