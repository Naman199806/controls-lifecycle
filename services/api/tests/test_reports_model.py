"""RiskReport model: deterministic build from plain inputs (no store, no clock, no LLM).

The snapshot lives in tests/fixtures/report_snapshot_machine.json. To refresh it after an
intended change: REPORT_SNAPSHOT_UPDATE=1 pytest tests/test_reports_model.py
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import pytest
from parser import Device, Match
from rules import load_rules

from api.reports import (
    DeviceInput, LifecycleFact, MachineData, RiskReport, build_report, report_filename,
)

SNAPSHOT = Path(__file__).parent / "fixtures" / "report_snapshot_machine.json"
SRC = "https://example.test/lifecycle"


def dev(name, cat, series=None, *, fw=None, slot=None, ctl=False, keying=None,
        vendor="Rockwell Automation") -> Device:
    raw = f"{cat}/{series}" if series else cat
    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=raw, vendor=vendor,
                  firmware=fw, parent="Local", slot=slot, address=None, keying=keying, is_controller=ctl)


def lc(status, *, checked="2026-11-02", desc=None) -> LifecycleFact:
    if status == "unknown":
        return LifecycleFact.unknown()
    return LifecycleFact(status=status, source_url=f"{SRC}/{status}", checked_on=date.fromisoformat(checked),
                         description=desc)


def machine_data(matches=True) -> MachineData:
    devices = [
        DeviceInput(dev("Local", "1756-L61", "B", fw="20.011", slot=0, ctl=True),
                    lc("discontinued", desc="ControlLogix controller")),
        DeviceInput(dev("ENET_1", "1756-ENBT", "A", fw="6.001", slot=1, keying="Compatible Module"),
                    lc("end_of_life")),
        DeviceInput(dev("DI_Slot2", "1756-IB16", "A", slot=2), lc("active")),
        DeviceInput(dev("DO_Slot3", "1756-OB16E", "A", slot=3), lc("unknown")),
    ]
    m = None
    if matches:
        m = {
            "Local": Match("Local", "1756-L61", "B", "no_spare"),
            "ENET_1": Match("ENET_1", "1756-ENBT", "A", "series_mismatch", mismatch_series=["B"], mismatch_qty=2),
            "DI_Slot2": Match("DI_Slot2", "1756-IB16", "A", "exact", qty_available=3),
            "DO_Slot3": Match("DO_Slot3", "1756-OB16E", "A", "exact", qty_available=0),
        }
    return MachineData(name="Filler 3", line_name="Line 3", criticality=4, downtime_cost_per_hour=None,
                       devices=devices, matches=m)


def build(**kw) -> RiskReport:
    args = dict(company="Synthetic Foods Co", scope="machine", scope_name="Filler 3", plant_name="Plant 1",
                report_date=date(2026, 12, 7), machines=[machine_data()],
                rules=load_rules(include_synthetic=True))
    args.update(kw)
    return build_report(**args)


def test_snapshot():
    got = build().to_dict()
    if os.environ.get("REPORT_SNAPSHOT_UPDATE") or not SNAPSHOT.exists():
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(got, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert got == json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def test_deterministic_and_json_safe():
    a, b = build().to_dict(), build().to_dict()
    assert a == b
    json.dumps(a)  # dates are ISO strings, no dataclasses left


def test_cover():
    c = build().cover
    assert c.company == "Synthetic Foods Co"
    assert c.generated_by == "Racklore"
    assert c.report_date == date(2026, 12, 7)
    assert c.scope == "machine" and c.scope_name == "Filler 3" and c.plant_name == "Plant 1"


def test_summary_counts():
    s = build().summary
    assert s.devices == 4
    assert s.end_of_life == 1 and s.discontinued == 1
    # no exact spare on the shelf: Local (no_spare), ENET_1 (other series only), DO_Slot3 (qty 0)
    assert s.no_spare == 3
    assert s.spares_checked is True
    assert s.top_risk_score == max(d.risk_score for d in build().devices)


def test_devices_sorted_by_risk_desc():
    rows = build().devices
    scores = [r.risk_score for r in rows]
    assert scores == sorted(scores, reverse=True)
    assert rows[0].device_name == "Local"  # discontinued + no spare
    assert rows[-1].device_name == "DI_Slot2"  # active, 3 exact spares


def test_device_row_fields():
    rows = {r.device_name: r for r in build().devices}
    enet = rows["ENET_1"]
    assert enet.catalog_number == "1756-ENBT/A"
    assert enet.vendor == "Rockwell Automation"
    assert enet.machine == "Filler 3" and enet.slot == 1
    assert enet.lifecycle.status == "end_of_life"
    assert enet.lifecycle.source_url == f"{SRC}/end_of_life"
    assert enet.lifecycle.checked_on == date(2026, 11, 2)
    assert enet.spares_on_shelf == 0 and "B" in enet.spare_note
    assert rows["DI_Slot2"].spares_on_shelf == 3
    assert rows["Local"].description == "ControlLogix controller"
    assert sum(f.points for f in enet.factors) == enet.risk_score


def test_unknown_lifecycle_has_no_source():
    do = {r.device_name: r for r in build().devices}["DO_Slot3"]
    assert do.lifecycle.status == "unknown"
    assert do.lifecycle.source_url is None and do.lifecycle.checked_on is None
    assert do.lifecycle.source_label == "Not checked yet"


def test_candidates_carry_rule_verdict_and_citation():
    enet = {r.device_name: r for r in build().devices}["ENET_1"]
    assert [c.catalog_number for c in enet.candidates] == ["1756-EN2T"]
    cand = enet.candidates[0]
    assert cand.verdict in {"compatible", "not_compatible", "needs_review"}
    assert cand.verdict_label.startswith("Rule verdict: ")
    assert cand.citations, "a shown candidate always cites the rules behind its verdict"
    assert all(c.source_url.startswith("http") for c in cand.citations)
    assert "ra-1756-enbt-successor" in {c.rule_id for c in cand.citations}


def test_candidates_default_needs_review_without_rules():
    from rules import RuleSet

    rows = build(rules=RuleSet()).devices
    assert all(not r.candidates for r in rows)  # no successor rule -> nothing shown


def test_uncited_compatible_is_downgraded(monkeypatch):
    from rules import Verdict

    import api.reports.build as b
    monkeypatch.setattr(b, "evaluate_replacement",
                        lambda *a, **k: Verdict(result="compatible", reasons=["x"], rule_ids=[], citations=[]))
    enet = {r.device_name: r for r in build().devices}["ENET_1"]
    assert enet.candidates[0].verdict == "needs_review"
    assert enet.candidates[0].verdict_label == "Rule verdict: Needs review"


def test_no_storeroom_means_spares_not_checked():
    r = build(machines=[machine_data(matches=False)])
    assert r.summary.spares_checked is False
    assert all(d.spares_on_shelf is None for d in r.devices)
    assert any("storeroom" in p.lower() for p in r.method.paragraphs)


def test_method_note_explains_score():
    m = build().method
    text = " ".join(m.paragraphs).lower()
    assert m.weights_version
    assert "lifecycle" in text and "spare" in text and "criticality" in text
    assert "not" in text and "safe to install" in text  # planning signal disclaimer
    assert set(m.bands) == {"low", "medium", "high", "critical"}


def test_sources_list_lifecycle_and_rules():
    kinds = {s.kind for s in build().sources}
    assert {"lifecycle", "rule", "weights"} <= kinds
    urls = {s.url for s in build().sources if s.kind == "lifecycle"}
    assert f"{SRC}/discontinued" in urls


def test_empty_scope():
    r = build(machines=[])
    assert r.summary.devices == 0 and r.summary.top_risk_score == 0 and r.devices == ()


def test_bad_scope_rejected():
    with pytest.raises(ValueError):
        build(scope="line")


@pytest.mark.parametrize("plant,machine,ext,expected", [
    ("Plant 1", None, "xlsx", "racklore-risk-plant-1-2026-12-07.xlsx"),
    ("Plant 1", "Filler #3", "pdf", "racklore-risk-plant-1-filler-3-2026-12-07.pdf"),
    ("Usine Été / Nord", None, "pdf", "racklore-risk-usine-ete-nord-2026-12-07.pdf"),
    ("***", None, "xlsx", "racklore-risk-report-2026-12-07.xlsx"),
])
def test_filename(plant, machine, ext, expected):
    assert report_filename(plant, machine, date(2026, 12, 7), ext) == expected
