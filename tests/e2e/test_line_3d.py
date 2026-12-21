"""E2E (brief 312): what the 3D view raises, for the sample line, from zero.

The published layout must give every machine a height and a footprint that can be extruded, and name the same machines as
the live endpoint, so each box gets a state.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_line_3d.py
"""
from __future__ import annotations

from test_line_layout import _post, client, engine, pytestmark, sample  # noqa: F401  (fixtures)


def test_published_layout_can_be_raised_to_3d(client):  # noqa: F811
    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name="Juice line 3")
    ids = {name: _post(client, f"/lines/{line['id']}/machines", name=name)["id"] for _, name, *_ in sample.MACHINES}
    url = f"/lines/{line['id']}/layout"
    assert client.put(f"{url}/draft", json=sample.drawing(ids)).status_code == 200
    _post(client, f"{url}/versions/1/publish")

    layout = client.get(url).json()["layout"]
    machines = [i for i in layout["items"] if i["kind"] == "machine"]
    assert {i["machine_id"] for i in machines} == set(ids.values())
    assert all(i["height_mm"] > 0 and len(i["footprint"]) >= 3 and "rotation_deg" in i for i in machines)
    live = client.get(f"/lines/{line['id']}/live", params={"params": 8}).json()["machines"]
    assert {m["id"] for m in live} == set(ids.values())
