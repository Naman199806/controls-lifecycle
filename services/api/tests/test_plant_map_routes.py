"""Brief 316: the plant map routes on a real Postgres (all migrations, RLS). Synthetic drawings only."""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import cov_pg
import pytest

from api.routes import plant_map as routes

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "sample_plant"))
import plant_plan  # noqa: E402

BOX = [[0, 0], [4000, 0], [4000, 2000], [0, 2000]]


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("plantmap")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def world(engine, tenants):
    from store import lines, machines, plants, tenant_session

    with tenant_session(engine, tenants[0].tid, tenants[0].owner) as s:
        plant = plants.create(s, "Sample Juice Co.").id
        ids = {n: str(lines.create(s, plant, n).id) for n, *_ in plant_plan.LINES}
        machines.create(s, uuid.UUID(ids["Juice line 3"]), "Filler")
        other = plants.create(s, "Second plant").id
    return {"plant": str(plant), "other": str(other), "lines": ids}


@pytest.fixture(scope="module")
def dxf(tmp_path_factory):
    return plant_plan.write(tmp_path_factory.mktemp("plan")).read_bytes()


@pytest.fixture
def api(engine, tenants, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    cov_pg.act(who, tenants[0])
    return c, who


def upload(dxf, name="plant_floor_plan.dxf"):
    return {"file": (name, dxf)}


def test_preview_matches_the_outlines_to_lines_and_writes_nothing(api, world, dxf):
    c, _ = api
    url = f"/plants/{world['plant']}/map"
    r = c.post(f"{url}/preview", files=upload(dxf))
    assert r.status_code == 200, r.text
    out = r.json()
    matched = {o["line_id"] for o in out["outlines"] if o["line_id"]}
    assert matched == set(world["lines"].values()) and out["lines_unmatched"] == []
    assert out["width_mm"] == 80000 and out["depth_mm"] == 40000 and out["units"] == "mm"
    assert out["background_svg"].startswith("<svg") and "<script" not in out["background_svg"]
    assert c.get(url).json()["plan"] is None


def test_save_then_read_the_map_and_its_live_states(api, world, dxf):
    c, _ = api
    url = f"/plants/{world['plant']}/map"
    outlines = c.post(f"{url}/preview", files=upload(dxf)).json()["outlines"]
    places = [{"line_id": o["line_id"], "footprint": o["footprint"]} for o in outlines if o["line_id"]]
    r = c.post(f"{url}/plan", files=upload(dxf), data={"places": json.dumps(places)})
    assert r.status_code == 200 and r.json() == {"placed": 3}, r.text
    got = c.get(url).json()
    assert got["plan"]["width_mm"] == 80000 and got["can_edit"]
    assert [x["name"] for x in got["lines"]] == ["Juice line 1", "Juice line 2", "Juice line 3"]
    assert all(x["footprint"] and x["drawing"] is None and x["oee"] is None and x["oee_band"] == "none"
               for x in got["lines"])
    assert all(x["marks"] for x in got["lines"])                      # no data: said, not silently blank
    assert {p["name"] for p in got["plants"]} == {"Sample Juice Co.", "Second plant"}
    live = c.get(f"{url}/live").json()["lines"]
    assert {x["state"] for x in live} == {"unknown"} and sum(x["machines"] for x in live) == 1


def test_bad_uploads_and_places_are_refused(api, world, dxf):
    c, _ = api
    url = f"/plants/{world['plant']}/map"
    line = world["lines"]["Juice line 1"]
    assert c.post(f"{url}/preview", files=upload(b"x", "plan.pdf")).status_code == 422
    assert c.post(f"{url}/preview", files=upload(b"not a drawing")).status_code == 422
    assert c.post(f"{url}/preview", files=upload(b"0\n" * (routes.MAX_PLAN_BYTES), "big.dxf")).status_code == 413
    for places in ("nonsense", json.dumps([{"line_id": line, "footprint": [[0, 0], [1, 1]]}]),
                   json.dumps([{"line_id": line, "footprint": BOX}] * 2),
                   json.dumps([{"line_id": line, "footprint": [[0, 0], [999999, 0], [0, 1]]}]),
                   json.dumps([{"line_id": str(uuid.uuid4()), "footprint": BOX}])):
        r = c.post(f"{url}/plan", files=upload(dxf), data={"places": places})
        assert r.status_code == 422, (places[:60], r.text)


def test_another_company_and_a_person_outside_the_plant(api, world, tenants, dxf):
    c, who = api
    url = f"/plants/{world['plant']}/map"
    cov_pg.act(who, tenants[1])
    for r in (c.get(url), c.get(f"{url}/live"), c.post(f"{url}/preview", files=upload(dxf))):
        assert r.status_code in (403, 404), r.text
