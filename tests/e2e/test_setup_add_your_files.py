"""E2E, brief 329: the sample plant's files, when their names differ from ours.

The plant calls its line "Juice line 3" and its machines "Filler", "Capper" and so on. The asset register says "LINE3"
and "Rotary filler 40 valve". A person answers once per name; every later file uses the answer. PLC and drive rows
become devices of a machine. All data is the invented plant of ``scripts/sample_plant/``. Only the Racklore API is
called.
"""
from __future__ import annotations

import os

import pytest

from test_from_zero import Run, client, engine, make_files  # noqa: F401 - the same from-zero app, database and files

pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")


def test_one_answer_per_name_then_every_file_agrees(client, tmp_path):  # noqa: F811
    files = tmp_path / "sample_plant"
    truth = make_files.make(files)
    c, run = client, Run(client, files, truth)
    plant = c.post("/plants", json={"name": truth["plant"]}).json()["id"]
    line = c.post(f"/plants/{plant}/lines", json={"name": truth["line"]}).json()["id"]
    ids = {n: c.post(f"/lines/{line}/machines", json={"name": n}).json()["id"] for n in truth["machines"]}

    def check(kind, *names, **scope):
        r = c.post("/known-names/check", json={"kind": kind, "names": list(names), **scope})
        assert r.status_code == 200, r.text
        return r.json()["items"]

    def answer(kind, name, target, same=True):
        r = c.post("/known-names", json={"kind": kind, "name": name, "target_id": target, "same": same})
        assert r.status_code == 200, r.text

    # ---- "Is this the same line?", asked until answered, never guessed ------------------------------------------
    (got,) = check("line", "LINE3")
    assert (got["status"], got["target"]["id"]) == ("ask", line)
    (got,) = check("line", "Line 4")
    assert got["status"] == "none"
    answer("line", "LINE3", line)
    assert [i["status"] for i in check("line", "LINE3", "Line-03", truth["line"])] == ["known", "known", "exact"]
    (got,) = check("line", "Juice 3")
    assert got["status"] == "ask"
    answer("line", "Juice 3", line, same=False)
    assert check("line", "Juice 3")[0]["status"] == "none", "a no is not asked again"

    # ---- the same for machines, from the asset register's descriptions -------------------------------------------
    preview = run.up("/assets/preview", "maximo_assets_LINE3.csv")
    assert sorted(d["external_id"] for d in preview["device_rows"]) == [
        "JL3-CAP-PLC", "JL3-FIL-PLC", "JL3-LBL-PLC", "JL3-VFD-INF"]
    on = {d["external_id"]: d["suggested_parent"] for d in preview["device_rows"]}
    assert on == {"JL3-CAP-PLC": "JL3-CAP-01", "JL3-FIL-PLC": "JL3-FIL-01", "JL3-LBL-PLC": "JL3-LBL-01",
                  "JL3-VFD-INF": None}
    asked = check("machine", *[row[1] for row in preview["machine_rows"]])
    assert [i["status"] for i in asked] == ["ask"] * 5
    for i in asked:
        answer("machine", i["name"], i["target"]["id"])
    on["JL3-VFD-INF"] = "JL3-FIL-01"

    # ---- the register lands on the line and machines already there ------------------------------------------------
    import json

    done = run.wait(run.up("/assets/import", "maximo_assets_LINE3.csv", plant_id=plant, device_rows=json.dumps(on),
                           normalize="false"))
    assert (done["lines_created"], done["machines_created"], done["machines_updated"], done["devices_added"]) == (
        0, 0, 5, 4), done
    assert [x["name"] for x in c.get(f"/plants/{plant}/lines").json()["items"]] == [truth["line"]]
    machines = c.get(f"/lines/{line}/machines").json()["items"]
    assert sorted(m["name"] for m in machines) == sorted(truth["machines"]), "the plant's names are kept"
    installed = c.get("/installed-devices").json()["items"]
    assert sorted((d["name"], d["machine_name"]) for d in installed) == [
        ("JL3-CAP-PLC", "Capper"), ("JL3-FIL-PLC", "Filler"), ("JL3-LBL-PLC", "Labeler"), ("JL3-VFD-INF", "Filler")]

    # ---- so the work orders match by asset ID with nothing to do by hand -----------------------------------------
    wo = run.wait(run.up("/work-orders/import", "maximo_workorders_LINE3.csv"))
    assert wo["matched_rows"] == truth["files"]["maximo_workorders_LINE3.csv"]["rows"], wo

    # ---- and a stop log that calls the line something else matches too --------------------------------------------
    renamed = (files / "MES_L3_downtime_Nov2026.csv").read_text(encoding="utf-8").replace(truth["line"], "LINE3")
    (files / "stops_LINE3.csv").write_bytes(renamed.encode())
    mes = run.up("/kpis/import", "stops_LINE3.csv", kind="downtime")
    assert (mes["matched_rows"], mes["unmatched_rows"]) == (mes["imported_rows"], 0), mes["unmatched"][:3]

    # ---- a PM list naming a machine differently says what was expected, then takes the answer --------------------
    pm = (files / "pm_tasks_LINE3.csv").read_text(encoding="utf-8").replace("\nFiller,", "\nFilling machine,")
    (files / "pm_renamed.csv").write_bytes(pm.encode())
    first = run.up(f"/lines/{line}/pm/tasks/import", "pm_renamed.csv")
    (bad,) = first["rejected"]
    assert bad["unknown_machine"] == "Filling machine" and "Expected one of: Capper" in bad["reason"]
    answer("machine", "Filling machine", ids["Filler"])
    assert run.up(f"/lines/{line}/pm/tasks/import", "pm_renamed.csv")["rejected"] == []
