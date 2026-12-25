"""Brief 352: machine sizes on a real Postgres with RLS: each source, a rename, 60 guesses, data sheets, and no reading
across companies. Invented machines and sheets only."""
from __future__ import annotations

import uuid

import cov_pg
import pytest

from api.routes import layout as layout_routes
from api.routes import machine_sizes as routes


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("machine_sizes")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture
def api(engine, tenants, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router, layout_routes.router)
    cov_pg.act(who, tenants[0])
    return c, who


def session(engine, tenant):
    from store import tenant_session
    return tenant_session(engine, tenant.tid, tenant.owner)


def make_line(engine, tenant, *names, model=None):
    from sqlalchemy import text
    from store import machines

    _, line = cov_pg.plant_line(engine, tenant, f"Plant {uuid.uuid4().hex[:6]}", f"Line {uuid.uuid4().hex[:6]}")
    with session(engine, tenant) as s:
        ids = [str(machines.create(s, line, n).id) for n in names]
        if model:
            s.conn.execute(text("update machine set oem = 'SampleCo', model = :m where line_id = :l"),
                           {"m": model, "l": line})
    return str(line), ids


def rect(x, y, w, d):
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]


def placed(machine_id, w, d, source="set", x=0, **kw):
    return {"id": str(uuid.uuid4()), "kind": "machine", "machine_id": machine_id, "footprint": rect(x, 0, w, d),
            "height_mm": 2100, "size_source": source, **kw}


def drawing(*items):
    return {"width_mm": 500000, "depth_mm": 20000, "items": list(items)}


def sizes(c, line):
    r = c.get(f"/lines/{line}/machine-sizes")
    assert r.status_code == 200, r.text
    return {m["name"]: m for m in r.json()["machines"]}


def test_a_guess_then_the_same_model_on_another_line_then_the_data_sheet_then_the_3d_model(api, engine, tenants):
    from store import documents, machine_models, manual_scans
    from jobqueue import get_documents

    c, _ = api
    model = f"X-{uuid.uuid4().hex[:6]}"
    other, (other_id,) = make_line(engine, tenants[0], "Filler", model=model)
    line, (mid,) = make_line(engine, tenants[0], "Filler 2", model=model)

    got = sizes(c, line)["Filler 2"]
    assert got["source"] == "guess" and (got["width_mm"], got["depth_mm"]) == (2500, 2500) and "not measured" in got["note"]

    # a guess placed elsewhere is not passed on as a measurement
    assert c.put(f"/lines/{other}/layout/draft", json=drawing(placed(other_id, 2600, 1500, "guess"))).status_code == 200
    assert sizes(c, line)["Filler 2"]["source"] == "guess"
    assert c.put(f"/lines/{other}/layout/draft", json=drawing(placed(other_id, 2600, 1500))).status_code == 200
    got = sizes(c, line)["Filler 2"]
    assert (got["source"], got["width_mm"], got["depth_mm"], got["height_mm"]) == ("same_model", 2600, 1500, 2100)
    assert "Filler on Line" in got["note"]

    data = b"%PDF-1.4 sample"
    with session(engine, tenants[0]) as s:
        doc = documents.create(s, "manual", "SAMPLE_sheet.pdf", uuid.uuid4().hex * 2, len(data), f"{uuid.uuid4().hex}.pdf")
        get_documents().put(doc.storage_ref, tenants[0].tid, data)
        manual_scans.register(s, uuid.UUID(mid), doc.id, page_count=1, pages_read=1, text_pages=1, scan_pages=[])
    assert c.get(f"/lines/{line}/machine-sizes").json()["unread_data_sheets"] == 1

    from parser.documents import PdfDocument, PdfPage
    page = PdfPage(1, ("Dimensions (L x W x H): 3100 x 1400 x 2200 mm", "Service clearance: 800 mm"))
    routes_read = routes.read_pdf
    routes.read_pdf = lambda data, **kw: PdfDocument((page,), 1)
    try:
        r = c.post(f"/lines/{line}/machine-sizes/read-data-sheets")
    finally:
        routes.read_pdf = routes_read
    assert r.status_code == 200, r.text
    assert r.json()["unread_data_sheets"] == 0
    got = sizes(c, line)["Filler 2"]
    assert (got["source"], got["width_mm"], got["depth_mm"], got["clear_mm"]) == ("data_sheet", 3100, 1400, 800)

    with session(engine, tenants[0]) as s:
        machine_models.set_upload(s, uuid.UUID(mid), file_name="SAMPLE.step", source_ref="x", sha256="a" * 64, size=1)
        machine_models.record_ready(s, uuid.UUID(mid), "a" * 64, lods=[], size_mm=[4000, 2000, 1800])
    got = sizes(c, line)["Filler 2"]
    assert (got["source"], got["width_mm"], got["depth_mm"], got["height_mm"]) == ("model", 4000, 1800, 2000)


def test_a_renamed_machine_keeps_its_placed_size_and_source(api, engine, tenants):
    from sqlalchemy import text

    c, _ = api
    line, (mid,) = make_line(engine, tenants[0], "Capper")
    body = drawing(placed(mid, 1900, 1100, "confirmed", size_note="Checked on the floor", clear_mm=600))
    assert c.put(f"/lines/{line}/layout/draft", json=body).status_code == 200
    with session(engine, tenants[0]) as s:
        s.conn.execute(text("update machine set name = 'Capper north' where id = :m"), {"m": mid})
    item = c.get(f"/lines/{line}/layout/versions/1").json()["layout"]["items"][0]
    assert item["machine_name"] == "Capper north" and item["size_source"] == "confirmed" and item["clear_mm"] == 600
    assert list(sizes(c, line)) == ["Capper north"]


def test_sixty_guesses_are_saved_and_stay_guesses(api, engine, tenants):
    c, _ = api
    line, ids = make_line(engine, tenants[0], *[f"Station {n + 1}" for n in range(60)])
    items = [placed(m, 2000, 1500, "guess", x=n * 3000) for n, m in enumerate(ids)]
    r = c.put(f"/lines/{line}/layout/draft", json=drawing(*items))
    assert r.status_code == 200, r.text
    assert [i["size_source"] for i in r.json()["layout"]["items"]] == ["guess"] * 60
    assert [m["source"] for m in sizes(c, line).values()] == ["guess"] * 60


def test_floor_parts_are_kept_and_belong_only_to_walls_and_zones(api, engine, tenants):
    c, _ = api
    line, (mid,) = make_line(engine, tenants[0], "Oven")
    column = {"id": str(uuid.uuid4()), "kind": "wall", "footprint": rect(5000, 0, 400, 400), "part": "column"}
    machine = placed(mid, 2000, 1500, part="aisle")
    got = c.put(f"/lines/{line}/layout/draft", json=drawing(column, machine)).json()["layout"]["items"]
    assert {i["kind"]: i["part"] for i in got} == {"wall": "column", "machine": None}
    assert c.put(f"/lines/{line}/layout/draft", json=drawing({**column, "part": "moat"})).status_code == 422


def test_nothing_is_read_across_companies(api, engine, tenants):
    c, who = api
    model = f"Y-{uuid.uuid4().hex[:6]}"
    theirs, (their_id,) = make_line(engine, tenants[1], "Filler", model=model)
    cov_pg.act(who, tenants[1])
    assert c.put(f"/lines/{theirs}/layout/draft", json=drawing(placed(their_id, 9000, 9000))).status_code == 200
    cov_pg.act(who, tenants[0])
    line, _ids = make_line(engine, tenants[0], "Filler", model=model)
    assert sizes(c, line)["Filler"]["source"] == "guess"
    assert c.get(f"/lines/{theirs}/machine-sizes").status_code == 404
    assert c.post(f"/lines/{theirs}/machine-sizes/read-data-sheets").status_code == 404
    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.post(f"/lines/{line}/machine-sizes/read-data-sheets").status_code == 403
