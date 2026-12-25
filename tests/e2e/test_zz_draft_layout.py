"""E2E (brief 343): no floor plan, still a map. From zero: a tenant, a line, imported machines and no layout; the draft
is made from the machine order, published, split into areas, confirmed or replaced by a real plan; a photo lies under it.

Run: STORE_TEST_DATABASE_URL=... pytest <this file>. Synthetic data only.
"""
from __future__ import annotations

import io
import os
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")

#: an invented 14 machine bottling line, in the order product flows
LINE = ["Depalletizer", "Rinser", "Filler", "Capper", "Cap check", "Pasteurizer", "Labeller", "Date coder",
        "Label check", "Accumulation table", "Case packer", "Case sealer", "Palletizer", "Stretch wrapper"]


def _url() -> str:
    url = os.environ["STORE_TEST_DATABASE_URL"]
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def client(engine, monkeypatch, tmp_path, request):
    from fastapi.testclient import TestClient
    from sqlalchemy import text

    tid, uid = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant (id, name) values (:t, 'Sample Juice Co.')"), {"t": tid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    env = {"APP_ENV": "dev", "DATABASE_URL": _url(), "DEV_TENANT_ID": str(tid), "DEV_USER_ID": str(uid),
           "DOCUMENT_STORE": "local", "DOCUMENT_ROOT": str(tmp_path)}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    for k in ("REDIS_URL", "INGEST_API_KEY", "JOBS_MODE", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL",
              "API_KEYS_JSON"):
        monkeypatch.delenv(k, raising=False)
    from api.core.settings import get_settings

    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)
    monkeypatch.setattr("api.db._engine_for", lambda url: engine)
    from api.main import create_app

    with TestClient(create_app()) as c:
        yield c


def make_line(client, names):
    plant = client.post("/plants", json={"name": f"Sample Juice Co. {uuid.uuid4().hex[:6]}"}).json()["id"]
    line = client.post(f"/plants/{plant}/lines", json={"name": "Sample bottling line"}).json()["id"]
    for name in names:
        assert client.post(f"/lines/{line}/machines", json={"name": name}).status_code < 300
    return plant, line


def status(client, line):
    r = client.get(f"/lines/{line}/draft-layout")
    assert r.status_code == 200, r.text
    return r.json()


def use_the_draft(client, line):
    r = client.post(f"/lines/{line}/draft-layout", json={"order": status(client, line)["order"]})
    assert r.status_code == 201, r.text
    return r.json()["version"]


def publish(client, line, version):
    r = client.post(f"/lines/{line}/layout/versions/{version}/publish")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("count", [3, 14, 60])
def test_machines_and_no_layout_to_a_published_map(client, count):
    names = (LINE * 5)[:count] if count != 14 else LINE
    names = [n if count <= 14 else f"{n} {i + 1}" for i, n in enumerate(names)]
    plant, line = make_line(client, names)

    before = status(client, line)
    assert (before["made"], before["has_drawing"], before["can_draft"]) == (False, False, True)
    assert len(before["order"]) == count and before["basis"] in ("names", "numbers")
    assert all("not measured" in m["source"] for m in before["machines"])
    assert client.get(f"/lines/{line}/layout").json()["layout"] is None

    version = use_the_draft(client, line)
    opened = client.get(f"/lines/{line}/layout/versions/{version}").json()
    assert opened["issues"] == [] and opened["layout"]["status"] == "draft"
    assert sum(i["kind"] == "machine" for i in opened["layout"]["items"]) == count
    assert status(client, line)["newest_not_to_scale"] is True
    publish(client, line, version)
    after = status(client, line)
    assert after["published_not_to_scale"] is True and after["basis"] == "approved"
    assert client.get(f"/plants/{plant}/draft-layouts").json()["line_ids"] == [line]

    if count == 14:
        ids = [e["machine_id"] for e in after["order"]]
        areas = [{"id": "a1", "name": "Filling", "machine_ids": ids[:7]},
                 {"id": "a2", "name": "Packing", "machine_ids": ids[7:]}]
        assert client.put(f"/lines/{line}/areas", json={"areas": areas}).status_code == 200

    confirmed = client.post(f"/lines/{line}/draft-layout/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["published_not_to_scale"] is False and confirmed.json()["confirmed_at"]
    assert client.get(f"/plants/{plant}/draft-layouts").json()["line_ids"] == []
    assert confirmed.json()["can_draft"] is False
    assert client.post(f"/lines/{line}/draft-layout", json={"order": after["order"]}).status_code == 409


def test_a_real_floor_plan_replaces_the_draft_and_keeps_areas_and_shapes(client):
    _, line = make_line(client, LINE)
    version = use_the_draft(client, line)
    drawn = publish(client, line, version)
    ids = [e["machine_id"] for e in status(client, line)["order"]]
    areas = [{"id": "a1", "name": "Filling", "machine_ids": ids}]
    assert client.put(f"/lines/{line}/areas", json={"areas": areas}).status_code == 200
    assert client.put(f"/machines/{ids[0]}/shape", json={"shape": "robot"}).status_code == 200

    # what the import screen saves: the plan's footprints, matched to the same machines
    body = {"width_mm": 60000, "depth_mm": 20000, "note": "Imported from sample_plan.dxf",
            "items": [{"id": str(uuid.uuid4()), "kind": "machine", "machine_id": m,
                       "footprint": [[i * 3000, 0], [i * 3000 + 2000, 0], [i * 3000 + 2000, 2000], [i * 3000, 2000]]}
                      for i, m in enumerate(ids)]}
    plan = client.put(f"/lines/{line}/layout/draft", json=body).json()["layout"]["version"]
    assert client.post(f"/lines/{line}/draft-layout/replaced", json={"version": plan}).status_code == 200
    now = status(client, line)
    assert now["published_not_to_scale"] is True and now["newest_not_to_scale"] is False   # until it is published
    publish(client, line, plan)
    assert status(client, line)["published_not_to_scale"] is False
    assert client.get(f"/lines/{line}/areas").json()["areas"][0]["machine_ids"] == ids
    shapes = client.get(f"/machines/{ids[0]}/line-shapes").json()["items"]
    assert next(s for s in shapes if s["machine_id"] == ids[0])["shape"] == "robot"

    # an old draft brought back is a draft again
    restored = client.post(f"/lines/{line}/layout/versions/{drawn['version']}/restore").json()["layout"]["version"]
    assert status(client, line)["newest_not_to_scale"] is True
    publish(client, line, restored)
    assert status(client, line)["published_not_to_scale"] is True


def test_a_drawing_made_by_hand_is_never_drawn_over_and_a_bad_order_is_said(client):
    _, line = make_line(client, ["Filler", "Capper"])
    order = status(client, line)["order"]
    bad = client.post(f"/lines/{line}/draft-layout", json={"order": [order[0], order[0]]})
    assert bad.status_code == 422 and "twice" in bad.json()["detail"]
    assert client.put(f"/lines/{line}/layout/draft", json={"width_mm": 9000, "depth_mm": 9000}).status_code == 200
    assert status(client, line)["can_draft"] is False
    assert client.post(f"/lines/{line}/draft-layout", json={"order": order}).status_code == 409
    assert client.post(f"/lines/{line}/draft-layout/confirm").status_code == 404
    assert client.get(f"/lines/{uuid.uuid4()}/draft-layout").status_code == 404


def test_a_photo_lies_under_the_drawing_without_its_hidden_data(client):
    from PIL import Image

    _, line = make_line(client, ["Filler", "Capper"])
    version = use_the_draft(client, line)
    photo = io.BytesIO()
    exif = Image.Exif()
    exif[0x010F] = "SampleCameraMaker"
    Image.new("RGB", (400, 200), "white").save(photo, "JPEG", exif=exif)

    saved = client.post(f"/lines/{line}/layout-picture", files={"file": ("sketch.jpg", photo.getvalue(), "image/jpeg")})
    assert saved.status_code == 201, saved.text
    assert (saved.json()["width_px"], saved.json()["height_px"]) == (400, 200)
    doc = saved.json()["document_id"]
    assert client.get(f"/lines/{line}/layout-picture/{doc}").status_code == 404     # not under any drawing yet

    drawing = client.get(f"/lines/{line}/layout/versions/{version}").json()["layout"]
    body = {k: drawing[k] for k in ("width_mm", "depth_mm", "note", "links")}
    body["items"] = [{k: v for k, v in i.items() if k != "machine_name"} for i in drawing["items"]]
    body["background"] = {"document_id": doc, "mm_per_unit": 25.0}
    assert client.put(f"/lines/{line}/layout/versions/{version}", json=body).status_code == 200
    svg = client.get(f"/lines/{line}/layout-picture/{doc}").json()["svg"]
    assert svg.startswith("<svg") and "data:image/jpeg;base64," in svg and 'viewBox="0 0 400 200"' in svg
    import base64

    stored = base64.b64decode(svg.split("base64,")[1].split('"')[0])
    assert b"SampleCameraMaker" not in stored
    assert status(client, line)["newest_not_to_scale"] is True                      # a photo gives no scale

    for name, data in (("plan.svg", b"<svg/>"), ("notes.txt", b"hello")):
        assert client.post(f"/lines/{line}/layout-picture", files={"file": (name, data)}).status_code == 422
