"""The go-live rehearsal (brief 207): one simulated shift on a plant's own stations and mapped tags.
Pure: no network, no clock. Always labelled SIMULATED."""
from __future__ import annotations

import json

import pytest

from plantsim import rehearse as rh
from plantsim.__main__ import main
from plantsim.report import SIM_LABEL


def tag(address: str, role: str, machine: str = "Filler") -> dict:
    return {"address": address, "role": role, "machine": machine}


def full_station(name: str = "Filler") -> dict:
    roles = ("run_state", "good_count", "reject_count", "fault_code", "speed")
    return {"name": name, "machines": [name], "tags": [tag(f"ns=2;s={name}.{r}", r, name) for r in roles]}


def setup(*stations: dict) -> dict:
    return {"plant_id": "11111111-1111-1111-1111-111111111111", "plant_name": "Plant 1", "stations": list(stations)}


def by_name(rep: dict) -> dict:
    return {c["name"]: c for c in rep["checks"]}


def test_a_fully_mapped_line_passes_every_check_and_says_it_is_simulated():
    rep = rh.rehearse(setup(full_station("Filler"), full_station("Capper")), seed=3)
    assert rep["simulated"] is True and SIM_LABEL.split(":")[0] in rep["label"] and "SIMULATED" in rep["label"]
    assert rep["passed"] == rep["total"] == len(rep["checks"]) and all(c["ok"] for c in rep["checks"])
    assert [s["name"] for s in rep["stations"]] == ["Filler", "Capper"] and all(s["ok"] for s in rep["stations"])
    assert rep["shift"]["stops"] > 5 and rep["shift"]["downtime_minutes"] > 0 and rep["shift"]["good_count"] > 1000
    assert rep["plant_id"] == "11111111-1111-1111-1111-111111111111"


def test_same_seed_same_report_and_another_seed_another_shift():
    a, b = rh.rehearse(setup(full_station()), seed=5), rh.rehearse(setup(full_station()), seed=5)
    a.pop("generated_at"), b.pop("generated_at")
    assert a == b
    assert rh.rehearse(setup(full_station()), seed=6)["shift"] != a["shift"]


def test_no_run_state_tag_anywhere_means_no_stops_can_be_seen():
    st = full_station()
    st["tags"] = [t for t in st["tags"] if t["role"] != "run_state"]
    rep = rh.rehearse(setup(st), seed=3)
    c = by_name(rep)
    assert c["Stops found match the simulated shift"]["ok"] is False
    assert "no run state" in c["Stops found match the simulated shift"]["detail"].lower()
    assert rep["stations"][0]["ok"] is False and "run_state" in rep["stations"][0]["detail"]
    assert rep["passed"] < rep["total"]


def test_a_station_without_tags_fails_but_the_others_are_judged_on_their_own():
    rep = rh.rehearse(setup(full_station("Filler"), {"name": "Labeller", "machines": ["Labeller"], "tags": []}), seed=3)
    st = {s["name"]: s for s in rep["stations"]}
    assert st["Filler"]["ok"] is True and st["Labeller"]["ok"] is False and st["Labeller"]["tags"] == 0


def test_unknown_roles_and_duplicate_or_empty_addresses_are_named():
    st = full_station()
    st["tags"] += [tag("ns=2;s=Filler.temp", "temperature"), tag("ns=2;s=Filler.run_state", "run_state"), tag("", "speed")]
    rep = rh.rehearse(setup(st), seed=3)
    c = by_name(rep)["Every mapped tag sent a value"]
    assert c["ok"] is False
    for needle in ("temperature", "ns=2;s=Filler.run_state", "empty address"):
        assert needle in c["detail"], needle


def test_fault_stops_without_a_fault_code_tag_are_flagged_but_do_not_hide_the_stops():
    st = full_station()
    st["tags"] = [t for t in st["tags"] if t["role"] != "fault_code"]
    c = by_name(rh.rehearse(setup(st), seed=3))
    assert c["Stops found match the simulated shift"]["ok"] is True
    assert c["Fault stops carry a fault code"]["ok"] is False


def test_no_stations_is_a_failed_rehearsal_not_a_crash():
    rep = rh.rehearse(setup(), seed=3)
    assert rep["total"] >= 1 and rep["passed"] < rep["total"] and rep["stations"] == []
    assert "no stations" in by_name(rep)["The line has stations with mapped tags"]["detail"].lower()


def test_the_report_fits_the_apis_limits():
    rep = rh.rehearse(setup(*[full_station(f"S{i}") for i in range(30)]), seed=1)
    assert len(rep["stations"]) == 30 and rep["passed"] == sum(c["ok"] for c in rep["checks"]) and rep["total"] == len(rep["checks"])
    assert all(len(c["detail"]) <= 500 and len(c["name"]) <= 200 for c in rep["checks"])


def test_cli_rehearse_writes_json_and_markdown(tmp_path, capsys):
    f = tmp_path / "setup.json"
    f.write_text(json.dumps(setup(full_station())), encoding="utf-8")
    assert main(["rehearse", "--setup", str(f), "--report", str(tmp_path / "out")]) == 0
    out = capsys.readouterr().out
    assert "SIMULATED" in out and "checks passed" in out
    doc = json.loads((tmp_path / "out" / "rehearsal-report.json").read_text(encoding="utf-8"))
    assert doc["simulated"] is True and doc["passed"] == doc["total"]
    assert "SIMULATED" in (tmp_path / "out" / "rehearsal-report.md").read_text(encoding="utf-8")


def test_cli_exit_code_is_1_when_a_check_fails(tmp_path):
    f = tmp_path / "setup.json"
    f.write_text(json.dumps(setup()), encoding="utf-8")
    assert main(["rehearse", "--setup", str(f)]) == 1


def test_cli_needs_a_setup_file_or_an_api(capsys):
    assert main(["rehearse"]) == 2
    assert "--setup" in capsys.readouterr().err


@pytest.mark.parametrize("role", rh.ROLES)
def test_every_known_role_is_simulated(role):
    assert role in {"run_state", "good_count", "reject_count", "fault_code", "speed"}
