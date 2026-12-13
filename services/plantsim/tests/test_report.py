import json

from plantsim import report as rp


def doc(ok=True):
    r = {"name": "network_drop", "title": "Network drop", "description": "d", "ok": ok, "seconds": 12.0, "error": None,
         "checks": [{"name": "stops", "ok": ok, "detail": "16/16", "expected_gap": "2 stops marked missing"}]}
    return rp.to_json(rp.SIM_LABEL, [r])


def test_report_is_labelled_simulated_and_lists_every_scenario_and_gap(tmp_path):
    md, js = rp.write(doc(), tmp_path)
    text = md.read_text(encoding="utf-8")
    assert "SIMULATED TEST" in text and "not validation on a real plant" in text
    assert "`network_drop`" in text and "2 stops marked missing" in text and "F3" in text
    data = json.loads(js.read_text(encoding="utf-8"))
    assert data["label"] == rp.SIM_LABEL and data["passed"] == 1 and data["total"] == 1


def test_failing_scenario_is_marked_fail():
    assert "**FAIL**" in rp.to_markdown(doc(ok=False))


def test_soak_report_has_its_own_label_and_no_simulation_findings():
    d = rp.to_json(rp.SOAK_LABEL, [])
    assert "SOAK ON DEMO EQUIPMENT" in rp.to_markdown(d) and d["findings"] == []
