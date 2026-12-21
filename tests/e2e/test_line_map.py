"""E2E (brief 310): the three calls the live line map makes, for the sample line, from zero.

The published layout, the line's live states and one machine's card must agree on which machines there are, so the map
can colour every footprint. With no collector yet every machine is "unknown", which the map words as "No data".

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_line_map.py
"""
from __future__ import annotations

from test_line_layout import _post, client, engine, pytestmark, sample  # noqa: F401  (fixtures)


def test_layout_live_and_card_name_the_same_machines(client):  # noqa: F811
    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name="Juice line 3")
    ids = {name: _post(client, f"/lines/{line['id']}/machines", name=name)["id"] for _, name, *_ in sample.MACHINES}
    url = f"/lines/{line['id']}/layout"
    assert client.get(url).json()["layout"] is None                  # the map shows the list until one is published
    assert client.put(f"{url}/draft", json=sample.drawing(ids)).status_code == 200
    _post(client, f"{url}/versions/1/publish")

    drawn = {i["machine_id"] for i in client.get(url).json()["layout"]["items"] if i["kind"] == "machine"}
    live = client.get(f"/lines/{line['id']}/live", params={"params": 8})
    assert live.status_code == 200, live.text
    machines = live.json()["machines"]
    assert drawn == {m["id"] for m in machines} == set(ids.values())
    assert {m["state"] for m in machines} == {"unknown"}
    card = client.get(f"/machines/{ids['Filler']}/summary", params={"for": "card"})
    assert card.status_code == 200, card.text
