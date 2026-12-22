"""E2E (brief 316): from zero, a plant's CAD floor plan puts every line of the plant on one map.

A new tenant, three lines and the sample Line 3 machines through the public API, then the SAMPLE plant drawing: proposed
outlines, confirmed and saved; Line 3's published layout (307) comes back on the map and every line has a live state.
Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_plant_map.py
"""
from __future__ import annotations

import json

from test_line_layout import _post, client, engine, pytestmark, sample  # noqa: F401  (fixtures)

import plant_plan  # noqa: E402  (test_line_layout put scripts/sample_plant on the path)


def test_every_line_of_the_plant_on_one_plan(client, tmp_path):  # noqa: F811
    plant = _post(client, "/plants", name="Sample plant")["id"]
    lines = {n: _post(client, f"/plants/{plant}/lines", name=n)["id"] for n, *_ in plant_plan.LINES}
    third = lines["Juice line 3"]
    machines = {name: _post(client, f"/lines/{third}/machines", name=name)["id"] for _, name, *_ in sample.MACHINES}
    assert client.put(f"/lines/{third}/layout/draft", json=sample.drawing(machines)).status_code == 200
    _post(client, f"/lines/{third}/layout/versions/1/publish")

    url, data = f"/plants/{plant}/map", plant_plan.write(tmp_path).read_bytes()
    preview = client.post(f"{url}/preview", files={"file": (plant_plan.FILE_NAME, data)})
    assert preview.status_code == 200, preview.text
    places = [{"line_id": o["line_id"], "footprint": o["footprint"]} for o in preview.json()["outlines"] if o["line_id"]]
    assert {p["line_id"] for p in places} == set(lines.values())
    saved = client.post(f"{url}/plan", files={"file": (plant_plan.FILE_NAME, data)}, data={"places": json.dumps(places)})
    assert saved.status_code == 200, saved.text

    got = client.get(url).json()
    by_id = {x["line_id"]: x for x in got["lines"]}
    assert all(by_id[i]["footprint"] for i in lines.values())
    assert sum(s["kind"] == "machine" for s in by_id[third]["drawing"]["shapes"]) == 5
    assert by_id[lines["Juice line 1"]]["drawing"] is None
    live = client.get(f"{url}/live").json()["lines"]
    assert {x["line_id"] for x in live} == set(lines.values()) and {x["state"] for x in live} == {"unknown"}
