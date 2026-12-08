"""Migration center source profiles, column detection, dry run and reconciliation (brief 105).

Every file under fixtures/ is synthetic. Each source profile gets at least one file that is detected,
mapped and dry-run through the same importer the import step uses.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from parser.migration import (
    ENTITIES, IMPORTABLE, SOURCES, Existing, ExistingMachine, MigrationParseError, detect_entity,
    detect_mapping, dry_run, natural_keys, parse_source, read_headers, reconcile, source_catalog,
)

FX = Path(__file__).parent / "fixtures"


def data(name: str) -> bytes:
    return (FX / name).read_bytes()


def prepare(source: str, name: str, entity: str | None = None):
    raw = data(name)
    headers = read_headers(raw)
    ent = entity or detect_entity(source, headers)
    m = detect_mapping(source, ent, headers)
    return raw, ent, m


# ---- catalog -------------------------------------------------------------------------------

def test_catalog_lists_every_source_family_with_what_we_take_how_and_never():
    groups = {s.group for s in SOURCES.values()}
    assert groups == {"cmms", "spreadsheet", "sql", "mes", "historian", "projects", "manuals"}
    for key in ("maximo", "sap_pm", "fiix", "maintainx", "upkeep", "limble", "emaint", "infor_eam",
                "spreadsheet", "sql_database", "ignition", "factorytalk", "aveva", "plex", "mes_generic",
                "pi", "canary", "historian_csv", "plc_projects", "manuals"):
        s = SOURCES[key]
        assert s.takes and s.methods and s.entities
        assert "never" in s.never.lower() and "write" in s.never.lower()
        assert set(s.methods) <= {"file_export", "read_only_api", "read_only_sql", "folder"}
        assert s.doc.startswith("docs/migration/") and s.doc.endswith(".md")
    assert "read_only_sql" in SOURCES["sql_database"].methods
    assert SOURCES["fiix"].api_sync == "fiix" and SOURCES["maintainx"].api_sync == "maintainx"
    assert SOURCES["maximo"].api_sync is None


def test_catalog_is_json_ready_and_stable_order():
    cat = source_catalog()
    assert [c["key"] for c in cat][:2] == ["maximo", "sap_pm"]
    assert all({"key", "label", "group", "entities", "methods", "takes", "never", "doc"} <= c.keys() for c in cat)
    assert source_catalog() == cat


def test_entities_have_required_field_groups():
    assert IMPORTABLE == ("assets", "work_orders", "downtime", "production")
    assert ("external_id",) in ENTITIES["assets"].required
    assert ENTITIES["process"].importable is False


# ---- detection per source profile ----------------------------------------------------------

@pytest.mark.parametrize("source,fixture,entity,fmt,expect", [
    ("maximo", "migration_maximo_assets.csv", "assets", "maximo", {"external_id": "ASSETNUM", "serial": "SERIALNUM"}),
    ("sap_pm", "migration_sap_pm_workorders.csv", "work_orders", "sap_pm", {"external_id": "Order"}),
    ("fiix", "migration_fiix_assets.csv", "assets", "fiix", {"external_id": "Code", "manufacturer": "Make"}),
    ("maintainx", "migration_maintainx_workorders.csv", "work_orders", "generic",
     {"external_id": "Work Order ID", "opened_at": "Created At", "asset_ref": "Asset",
      "downtime_minutes": "Downtime (min)"}),
    ("upkeep", "migration_upkeep_assets.csv", "assets", "generic",
     {"external_id": "Asset ID", "description": "Asset Name", "manufacturer": "Make", "serial": "Serial"}),
    ("limble", "migration_limble_assets.csv", "assets", "generic",
     {"external_id": "Asset ID", "description": "Asset Name", "location": "Location"}),
    ("emaint", "migration_emaint_workorders.csv", "work_orders", "generic",
     {"external_id": "WO Number", "opened_at": "Request Date", "asset_ref": "Asset ID"}),
    ("infor_eam", "migration_infor_eam_assets.csv", "assets", "generic",
     {"external_id": "Equipment", "location": "Department", "category": "Class"}),
    ("spreadsheet", "migration_spreadsheet_assets.csv", "assets", "generic",
     {"external_id": "Tag No", "description": "Machine", "manufacturer": "Brand", "location": "Area"}),
    ("ignition", "migration_ignition_downtime.csv", "downtime", "generic",
     {"start": "Start Time", "machine_ref": "Equipment", "line_ref": "Line"}),
    ("factorytalk", "migration_factorytalk_production.csv", "production", "generic",
     {"good": "Good Count", "line_ref": "Line", "ideal_cycle_seconds": "Ideal Cycle Time (s)"}),
    ("aveva", "migration_aveva_downtime.csv", "downtime", "generic",
     {"start": "Start", "machine_ref": "Equipment", "reason_code": "Fault Code"}),
    ("plex", "migration_plex_production.csv", "production", "generic",
     {"date": "Production Date", "machine_ref": "Workcenter", "ideal_rate_per_hour": "Rated Speed per Hour"}),
    ("pi", "migration_pi_process.csv", "process", "generic", {"timestamp": "Timestamp", "tag": "Tag", "value": "Value"}),
    ("canary", "migration_canary_process.csv", "process", "generic", {"timestamp": "Time"}),
])
def test_source_profile_detects_entity_and_columns(source, fixture, entity, fmt, expect):
    _, ent, m = prepare(source, fixture)
    assert ent == entity
    assert m.importer_format == fmt
    for fld, header in expect.items():
        assert m.column_map.get(fld) == header, (fld, m.column_map)
    assert m.missing == []
    assert set(m.matched_by) == set(m.column_map)
    assert set(m.matched_by.values()) <= {"importer_profile", "source_profile", "synonym", "template"}


def test_entity_must_be_one_the_source_offers():
    with pytest.raises(MigrationParseError) as e:
        detect_mapping("maximo", "production", ["Date", "Good"])
    assert e.value.code == "PARSER_MIGRATION_INVALID"
    with pytest.raises(MigrationParseError):
        detect_mapping("nope", "assets", ["x"])


def test_missing_required_fields_are_listed_not_guessed():
    m = detect_mapping("spreadsheet", "assets", ["Colour", "Weight"])
    assert m.column_map == {} and ["external_id"] in m.missing
    assert m.unmapped_headers == ["Colour", "Weight"]


def test_saved_template_wins_over_detection_and_ignores_headers_not_in_file():
    headers = read_headers(data("migration_spreadsheet_assets.csv"))
    m = detect_mapping("spreadsheet", "assets", headers,
                       template={"description": "Type", "serial": "Not In File", "external_id": "Tag No"})
    assert m.column_map["description"] == "Type" and m.matched_by["description"] == "template"
    assert "serial" not in m.column_map
    assert m.column_map["external_id"] == "Tag No"
    # a header is used for one field only
    assert list(m.column_map.values()).count("Type") == 1


def test_detection_is_deterministic():
    headers = read_headers(data("migration_upkeep_assets.csv"))
    assert detect_mapping("upkeep", "assets", headers) == detect_mapping("upkeep", "assets", headers)


def test_read_headers_rejects_empty_file():
    with pytest.raises(MigrationParseError):
        read_headers(b"   \n")


# ---- dry run -------------------------------------------------------------------------------

def test_dry_run_assets_counts_rejects_and_duplicates():
    raw, ent, m = prepare("maximo", "migration_maximo_assets.csv")
    parsed = parse_source(ent, raw, format=m.importer_format, column_map=m.column_map)
    existing = Existing(machines=(
        ExistingMachine(id="m1", name="Filler PLC cell", external_id="FL1-FILL", source_format="maximo",
                        serial="SN-1001", line_id="l1", plant_id="p1"),
        ExistingMachine(id="m2", name="Infeed conveyor", external_id=None, source_format=None,
                        serial=None, line_id="l1", plant_id="p1"),
    ), known_keys=frozenset({"FL1-FILL"}))
    r = dry_run(parsed, existing, plant_id="p1")
    assert (r.total_rows, r.valid_rows) == (5, 4)
    assert [x["row"] for x in r.rejected] == [6] and "id" in r.rejected[0]["reason"].lower()
    assert r.will_update == 1 and r.will_create == 3
    kinds = {(d["row"], d["by"], d["against"]) for d in r.duplicates}
    assert (5, "serial", "file") in kinds            # FL1-CAP2 repeats FL1-CAP's serial
    assert (5, "name", "file") in kinds              # and its name
    assert (4, "name", "existing") in kinds          # "Infeed conveyor" exists already, without an id
    assert r.written is False
    d = r.to_dict()
    assert d["counts"]["assets"] == 4 and d["entity"] == "assets" and d["format"] == "maximo"


def test_dry_run_asset_in_another_plant_is_rejected_like_the_importer_does():
    raw, ent, m = prepare("maximo", "migration_maximo_assets.csv")
    parsed = parse_source(ent, raw, format=m.importer_format, column_map=m.column_map)
    existing = Existing(machines=(ExistingMachine(id="m1", name="Filler PLC cell", external_id="FL1-FILL",
                                                  source_format="maximo", serial=None, line_id="l9",
                                                  plant_id="other"),),
                        known_keys=frozenset({"FL1-FILL"}))
    r = dry_run(parsed, existing, plant_id="p1")
    assert any(x["row"] == 2 and "another plant" in x["reason"] for x in r.rejected)
    assert r.will_update == 0


def test_dry_run_work_orders_finds_unmatched_machines_and_bad_dates():
    raw, ent, m = prepare("sap_pm", "migration_sap_pm_workorders.csv")
    parsed = parse_source(ent, raw, format=m.importer_format, column_map=m.column_map)
    existing = Existing(machines=(
        ExistingMachine(id="m1", name="FL1-FILL", external_id="FL1-FILL", source_format="maximo", serial=None,
                        line_id="l1", plant_id="p1"),
        ExistingMachine(id="m2", name="FL1-CAP", external_id="FL1-CAP", source_format="maximo", serial=None,
                        line_id="l1", plant_id="p1"),
    ))
    r = dry_run(parsed, existing)
    assert r.total_rows == 3 and r.valid_rows == 2
    assert r.rejected[0]["row"] == 4
    assert r.unmatched == []                          # both valid orders name a known machine
    assert r.will_create == 2


def test_dry_run_downtime_unmatched_machine_and_existing_keys():
    raw, ent, m = prepare("ignition", "migration_ignition_downtime.csv")
    parsed = parse_source(ent, raw, format=m.importer_format, column_map=m.column_map)
    keys = natural_keys(parsed)
    assert keys[0] == "Filler PLC cell|Filler line 1|2026-11-30T06:40:00+00:00"
    existing = Existing(
        machines=(ExistingMachine(id="m1", name="Filler PLC cell", external_id=None, source_format=None,
                                  serial=None, line_id="l1", plant_id="p1"),
                  ExistingMachine(id="m2", name="Capper press", external_id=None, source_format=None,
                                  serial=None, line_id="l1", plant_id="p1")),
        lines=(("l1", "Filler line 1"),), known_keys=frozenset({keys[0]}))
    r = dry_run(parsed, existing)
    assert (r.total_rows, r.valid_rows, len(r.rejected)) == (4, 3, 1)
    assert [u["ref"] for u in r.unmatched] == ["Labeller 9"]
    assert (r.will_update, r.will_create) == (1, 2)


def test_dry_run_production_and_process():
    raw, ent, m = prepare("factorytalk", "migration_factorytalk_production.csv")
    r = dry_run(parse_source(ent, raw, format=m.importer_format, column_map=m.column_map),
                Existing(lines=(("l1", "Filler line 1"),)))
    assert (r.valid_rows, r.unmatched) == (2, [])
    raw, ent, m = prepare("pi", "migration_pi_process.csv")
    r = dry_run(parse_source(ent, raw, format=m.importer_format, column_map=m.column_map), Existing())
    assert r.counts == {"parameters": 1, "samples": 2} and len(r.rejected) == 1
    assert r.importable is False


def test_parse_errors_carry_the_missing_fields():
    raw = data("migration_spreadsheet_assets.csv")
    with pytest.raises(MigrationParseError) as e:
        parse_source("assets", raw, format="generic", column_map={})
    assert e.value.code == "PARSER_MIGRATION_INVALID" and "missing" in e.value.details


# ---- reconciliation ------------------------------------------------------------------------

def test_reconcile_reports_missing_and_recent_work_orders():
    raw, ent, m = prepare("maintainx", "migration_maintainx_workorders.csv")
    parsed = parse_source(ent, raw, format=m.importer_format, column_map=m.column_map)
    now = datetime(2026, 11, 20, tzinfo=timezone.utc)
    rec = reconcile(parsed, ours=frozenset({"MX-10"}), ours_count=5, now=now)
    assert (rec.source_count, rec.matched, rec.ours_count) == (2, 1, 5)
    assert [x["key"] for x in rec.missing] == ["MX-11"]
    assert [x["key"] for x in rec.recent_missing] == ["MX-11"]
    assert rec.only_in_ours == 4 and rec.in_sync is False
    full = reconcile(parsed, ours=frozenset({"MX-10", "MX-11"}), ours_count=2, now=now)
    assert full.in_sync and full.missing == [] and full.to_dict()["only_in_ours"] == 0
