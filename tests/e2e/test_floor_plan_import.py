"""E2E (brief 308): from zero, import the SAMPLE floor plan of Juice line 3 and get its 5 machines proposed and matched.

An empty Postgres (every migration, RLS), the real app, a new tenant; plant, line and machines through the public
API; then the drawing. The import writes nothing;
the confirmed draft is then saved and published through the layout API (brief 307). Run: STORE_TEST_DATABASE_URL=... pytest <this file>
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")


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
        raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
        for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def client(engine, monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy import text

    tid, uid = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant (id, name) values (:t, 'Sample Juice Co.')"), {"t": tid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    for k, v in {"APP_ENV": "dev", "DATABASE_URL": _url(), "DEV_TENANT_ID": str(tid), "DEV_USER_ID": str(uid)}.items():
        monkeypatch.setenv(k, v)
    for k in ("REDIS_URL", "INGEST_API_KEY", "JOBS_MODE", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL",
              "API_KEYS_JSON"):
        monkeypatch.delenv(k, raising=False)
    from api.core.settings import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr("api.db._engine_for", lambda url: engine)
    from api.main import create_app

    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


def test_upload_match_edit_publish_and_see_it_on_the_map(client, tmp_path):
    """Brief 317: what the web screen does, through the real API, including the drawing behind the layout."""
    from jobqueue import configure_documents
    from jobqueue.documents import LocalDocumentStore
    from parser.cad_plan import write_sample_floor_plan

    truth = write_sample_floor_plan(tmp_path)
    data = (tmp_path / truth["file"]).read_bytes()
    plant = client.post("/plants", json={"name": "Sample Juice Co. (screen)"}).json()["id"]
    line = client.post(f"/plants/{plant}/lines", json={"name": "Juice line 3"}).json()["id"]
    for n in truth["machines"]:
        client.post(f"/lines/{line}/machines", json={"name": n})
    configure_documents(LocalDocumentStore(tmp_path / "docs"))
    try:
        out = client.post(f"/lines/{line}/layout-import/preview", files={"file": (truth["file"], data)}).json()
        items = [{"kind": i["kind"], "machine_id": i["machine_id"], "label": i["name"], "footprint_mm": i["footprint_mm"]}
                 for i in out["items"] if i["suggested"]]
        drawing = client.post(f"/lines/{line}/layout-import/confirm", json={
            "width_mm": out["width_mm"], "height_mm": out["height_mm"], "items": items}).json()["drawing"]
        behind = client.post(f"/lines/{line}/layout/background", files={"file": (truth["file"], data)})
        assert behind.status_code == 200, behind.text
        drawing["background"] = {"document_id": behind.json()["document_id"]}
        saved = client.put(f"/lines/{line}/layout/draft", json=drawing).json()["layout"]
        assert saved["status"] == "draft" and client.get(f"/lines/{line}/layout").json()["layout"] is None

        drawing["note"] = "checked on site"
        edited = client.put(f"/lines/{line}/layout/versions/{saved['version']}", json=drawing)
        assert edited.status_code == 200 and edited.json()["layout"]["version"] == saved["version"], edited.text
        assert client.post(f"/lines/{line}/layout/versions/{saved['version']}/publish").status_code == 200
        assert client.put(f"/lines/{line}/layout/versions/{saved['version']}", json=drawing).status_code == 409

        seen = client.get(f"/lines/{line}/layout").json()["layout"]
        assert seen["note"] == "checked on site" and sum(bool(i["machine_id"]) for i in seen["items"]) == 5
        svg = client.get(f"/lines/{line}/layout/background/{seen['background']['document_id']}").json()["svg"]
        assert svg.startswith("<svg ") and "SAMPLE DATA" in svg
        assert 'class="wall"' in svg      # brief 339: the 3D view raises the plan's walls from this mark
        assert len(client.get(f"/lines/{line}/layout/versions").json()["items"]) == 1
    finally:
        configure_documents(None)


def test_the_sample_floor_plan_from_zero(client, tmp_path):
    from parser.cad_plan import write_sample_floor_plan

    truth = write_sample_floor_plan(tmp_path)
    plant = client.post("/plants", json={"name": "Sample Juice Co."}).json()["id"]
    line = client.post(f"/plants/{plant}/lines", json={"name": "Juice line 3"}).json()["id"]
    ids = {n: client.post(f"/lines/{line}/machines", json={"name": n}).json()["id"] for n in truth["machines"]}

    r = client.post(f"/lines/{line}/layout-import/preview",
                    files={"file": (truth["file"], (tmp_path / truth["file"]).read_bytes())})
    assert r.status_code == 200, r.text
    out = r.json()
    matched = {i["machine_name"]: i["machine_id"] for i in out["items"] if i["machine_id"]}
    assert matched == ids and out["machines_unmatched"] == [] and out["needs"] == []
    assert sum(i["kind"] == "machine" for i in out["items"]) == 5

    body = {"width_mm": out["width_mm"], "height_mm": out["height_mm"],
            "items": [{"kind": i["kind"], "machine_id": i["machine_id"], "label": i["name"],
                       "footprint_mm": i["footprint_mm"]} for i in out["items"] if i["suggested"]]}
    draft = client.post(f"/lines/{line}/layout-import/confirm", json=body)
    assert draft.status_code == 200, draft.text
    assert sum(i["kind"] == "conveyor" for i in draft.json()["drawing"]["items"]) == truth["conveyors"]
    saved = client.put(f"/lines/{line}/layout/draft", json=draft.json()["drawing"])
    assert saved.status_code == 200 and saved.json()["issues"] == [], saved.text
    published = client.post(f"/lines/{line}/layout/versions/{saved.json()['layout']['version']}/publish")
    assert published.status_code == 200, published.text
    drawn = client.get(f"/lines/{line}/layout").json()["layout"]["items"]
    assert {i["machine_id"] for i in drawn if i["machine_id"]} == set(ids.values())
    assert client.post(f"/lines/{uuid.uuid4()}/layout-import/confirm", json=body).status_code == 404
