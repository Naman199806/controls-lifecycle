"""E2E (brief 352): machines land with their real size. From zero: a tenant, two lines and imported machines; each starts
as a guess, a person confirms one, the same model on the sister line then takes that size, and confirming a draft ends its
guesses. Run: STORE_TEST_DATABASE_URL=... pytest <this file>. Synthetic data only.
"""
from __future__ import annotations

import os
import uuid

import pytest

from test_zz_draft_layout import client, engine, make_line, use_the_draft  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")


def sizes(client, line):
    r = client.get(f"/lines/{line}/machine-sizes")
    assert r.status_code == 200, r.text
    return r.json()["machines"]


def place(client, line, got, source):
    items = [{"id": str(uuid.uuid4()), "kind": "machine", "machine_id": m["machine_id"], "label": m["name"],
              "footprint": [[x, 1000], [x + m["width_mm"], 1000], [x + m["width_mm"], 1000 + m["depth_mm"]], [x, 1000 + m["depth_mm"]]],
              "height_mm": m["height_mm"], "size_source": source or m["source"], "size_note": m["note"]}
             for n, m in enumerate(got) for x in [1000 + n * 8000]]
    r = client.put(f"/lines/{line}/layout/draft", json={"width_mm": 100000, "depth_mm": 20000, "items": items})
    assert r.status_code == 200, r.text
    return r.json()["layout"]


def test_sizes_from_a_guess_to_the_sister_line(client):  # noqa: F811
    _, first = make_line(client, [])
    _, second = make_line(client, [])
    for line in (first, second):
        r = client.post(f"/lines/{line}/machines", json={"name": "Filler", "oem": "SampleCo", "model": f"F-{first[-6:]}"})
        assert r.status_code < 300, r.text

    got = sizes(client, first)
    assert [(m["source"], m["width_mm"]) for m in got] == [("guess", 2500)]
    layout = place(client, first, got, None)
    assert layout["items"][0]["size_source"] == "guess"
    assert sizes(client, second)[0]["source"] == "guess"

    place(client, first, [{**got[0], "width_mm": 2700}], "confirmed")
    other = sizes(client, second)[0]
    assert (other["source"], other["width_mm"]) == ("same_model", 2700)


def test_a_drafts_sizes_are_guesses_until_the_draft_is_confirmed(client):  # noqa: F811
    _, line = make_line(client, ["Filler", "Capper", "Labeller"])
    version = use_the_draft(client, line)
    items = client.get(f"/lines/{line}/layout/versions/{version}").json()["layout"]["items"]
    assert {i["size_source"] for i in items if i["kind"] == "machine"} == {"guess"}
    assert client.post(f"/lines/{line}/draft-layout/confirm").status_code == 200
    items = client.get(f"/lines/{line}/layout/versions/{version}").json()["layout"]["items"]
    assert {i["size_source"] for i in items if i["kind"] == "machine"} == {"confirmed"}
