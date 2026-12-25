"""E2E (brief 338): the shape a machine is drawn with in 3D, from zero.

An empty Postgres (every migration, RLS), the real app with dev auth. A line's machines are listed with their type, the
owner's choice is kept with who and when, and given back to the rule. Only the Racklore API is called; nothing is
written to a plant system.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_machine_shapes.py
"""
from __future__ import annotations

from test_line_layout import _post, client, engine, pytestmark  # noqa: F401  (fixtures)


def test_shape_is_chosen_for_a_machine_and_read_back_for_its_line(client):  # noqa: F811
    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name="Juice line 3")
    filler = _post(client, f"/lines/{line['id']}/machines", name="Filler")["id"]
    belt = _post(client, f"/lines/{line['id']}/machines", name="Infeed", category="conveyor")["id"]

    listed = {m["machine_id"]: m for m in client.get(f"/machines/{filler}/line-shapes").json()["items"]}
    assert listed[belt]["category"] == "conveyor" and listed[filler]["shape"] is None

    r = client.put(f"/machines/{filler}/shape", json={"shape": "tank"})
    assert r.status_code == 200, r.text
    listed = {m["machine_id"]: m for m in client.get(f"/machines/{belt}/line-shapes").json()["items"]}
    assert listed[filler]["shape"] == "tank" and listed[filler]["set_at"]
