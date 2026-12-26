"""E2E (brief 307): the sample plant's line layout, from zero.

An empty Postgres (every migration, RLS), the real app with dev auth, a new tenant. A plant, "Juice line 3" and its five
machines are created, the SAMPLE drawing from ``scripts/sample_plant/layout.py`` is saved, published and read back in one
call, then changed and restored. Only the Racklore API is called; nothing is written to a plant system.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_line_layout.py
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "sample_plant"))

import layout as sample  # noqa: E402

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
    for k in ("INGEST_API_KEY", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL", "API_KEYS_JSON"):
        monkeypatch.delenv(k, raising=False)
    from api.core.settings import get_settings
    from api.db import _engine_for
    from api.main import create_app

    get_settings.cache_clear()
    with TestClient(create_app(), raise_server_exceptions=False) as c:
        yield c
    _engine_for.cache_clear()
    get_settings.cache_clear()


def _post(c, path: str, **body):
    r = c.post(path, json=body)
    assert r.status_code < 300, f"{path}: {r.status_code} {r.text}"
    return r.json()


def test_sample_layout_from_zero(client, tmp_path):
    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name="Juice line 3")
    ids = {name: _post(client, f"/lines/{line['id']}/machines", name=name)["id"] for _, name, *_ in sample.MACHINES}
    url = f"/lines/{line['id']}/layout"

    written = json.loads(sample.write(tmp_path).read_text(encoding="utf-8"))
    assert sum(i["kind"] == "machine" for i in written["items"]) == 5
    body = sample.drawing(ids)
    r = client.put(f"{url}/draft", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["issues"] == []
    _post(client, f"{url}/versions/1/publish")

    got = client.get(url).json()["layout"]
    machines = [i for i in got["items"] if i["kind"] == "machine"]
    assert {i["machine_id"] for i in machines} == set(ids.values()) and len(machines) == 5
    assert len(got["links"]) == 4 and got["units"] == "mm" and got["note"].startswith("Sample")
    assert len(client.get(url).content) < 16_000                                    # one small call

    assert client.put(f"{url}/draft", json={**body, "note": "Sample, changed"}).status_code == 200
    _post(client, f"{url}/versions/2/publish")
    assert _post(client, f"{url}/versions/1/restore")["layout"]["version"] == 3
    _post(client, f"{url}/versions/3/publish")
    assert client.get(url).json()["layout"]["note"].startswith("Sample data")
    assert [v["version"] for v in client.get(f"{url}/versions").json()["items"]] == [3, 2, 1]


def test_an_edited_drawing_is_saved_as_drafts_and_published(client):
    """Brief 311, the editor's calls: autosave sends the whole drawing; a draft with a problem cannot be published."""
    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name="Juice line 3")
    ids = {name: _post(client, f"/lines/{line['id']}/machines", name=name)["id"] for _, name, *_ in sample.MACHINES}
    url = f"/lines/{line['id']}/layout"
    body = sample.drawing(ids)
    filler = next(i for i in body["items"] if i.get("machine_id") == ids["Filler"])
    capper = next(i for i in body["items"] if i.get("machine_id") == ids["Capper"])
    home = capper["footprint"]

    capper["footprint"] = filler["footprint"]                  # dragged onto the filler: the draft is kept...
    first = client.put(f"{url}/draft", json=body).json()
    assert first["layout"]["version"] == 1 and {i["code"] for i in first["issues"]} == {"overlap"}
    assert client.post(f"{url}/versions/1/publish").status_code == 422          # ...but not published
    assert client.get(url).json()["layout"] is None

    capper["footprint"], capper["rotation_deg"] = home, 90     # put back and turned, then a conveyor drawn and linked
    extra = str(uuid.uuid4())
    body["items"].append({"id": extra, "kind": "conveyor", "label": "Conveyor 5", "height_mm": 900, "z": 1,
                          "rotation_deg": 45, "footprint": [[2000, 1000], [3414, 2414], [3060, 2768], [1646, 1354]]})
    body["links"].append({"id": str(uuid.uuid4()), "from_item": extra, "to_item": filler["id"], "kind": "scrap",
                          "buffer_units": None, "path": []})
    second = client.put(f"{url}/draft", json=body).json()
    assert second["issues"] == []
    assert [v["version"] for v in client.get(f"{url}/versions").json()["items"]] == [2, 1]
    _post(client, f"{url}/versions/2/publish")
    got = client.get(url).json()["layout"]
    assert next(i for i in got["items"] if i["id"] == capper["id"])["rotation_deg"] == 90
    assert len(got["links"]) == 5 and any(i["id"] == extra for i in got["items"])


def test_a_lock_on_an_item_is_kept_with_the_version(client):
    """Brief 350: a locked item is still locked when the drawing is read, published or restored."""
    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name="Juice line 3")
    ids = {name: _post(client, f"/lines/{line['id']}/machines", name=name)["id"] for _, name, *_ in sample.MACHINES}
    url = f"/lines/{line['id']}/layout"
    body = sample.drawing(ids)
    locked_id = body["items"][0]["id"]
    body["items"][0]["locked"] = True

    assert client.put(f"{url}/draft", json=body).status_code == 200
    _post(client, f"{url}/versions/1/publish")
    assert client.put(f"{url}/draft", json=sample.drawing(ids)).status_code == 200    # an unlocked second version
    restored = _post(client, f"{url}/versions/1/restore")["layout"]

    for items in (client.get(url).json()["layout"]["items"], restored["items"]):
        assert [i["id"] for i in items if i["locked"]] == [locked_id]


def test_a_belt_is_kept_with_its_link_and_reads_the_same_flow(client):
    """Brief 351: a link's belt (its conveyor, width and kept corners) is saved, published and restored; the flow the
    other views read is the same as with a bare link; a belt that is no conveyor is refused."""
    from rules.draft_layout import machine_links

    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name="Juice line 3")
    ids = {name: _post(client, f"/lines/{line['id']}/machines", name=name)["id"] for _, name, *_ in sample.MACHINES}
    url = f"/lines/{line['id']}/layout"
    body = sample.drawing(ids)

    def flow(drawing):
        from types import SimpleNamespace as NS

        items = [NS(id=i["id"], kind=i["kind"], machine_id=i.get("machine_id")) for i in drawing["items"]]
        return sorted((str(a), str(b), k) for a, b, k in machine_links(items, [NS(**x) for x in drawing["links"]]))

    assert client.put(f"{url}/draft", json=body).status_code == 200
    bare = client.get(f"{url}/versions/1").json()["layout"]
    assert [x["belt"] for x in bare["links"]] == [None] * 4                  # links without a belt still work
    before = flow(bare)

    conveyors = [i["id"] for i in body["items"] if i["kind"] == "conveyor"]
    for link, conveyor in zip(body["links"], conveyors):
        link["belt"] = {"item_id": conveyor, "width_mm": 600, "corners": []}
    body["links"][0]["belt"]["corners"] = [[6000, 8000]]
    saved = client.put(f"{url}/draft", json=body)
    assert saved.status_code == 200, saved.text
    version = saved.json()["layout"]["version"]
    _post(client, f"{url}/versions/{version}/publish")
    got = client.get(url).json()["layout"]
    assert {x["belt"]["item_id"] for x in got["links"]} == set(conveyors)
    assert [[6000, 8000]] in [x["belt"]["corners"] for x in got["links"]]
    assert flow(got) == before
    restored = _post(client, f"{url}/versions/{version}/restore")["layout"]
    assert sorted(x["belt"]["width_mm"] for x in restored["links"]) == [600] * 4

    body["links"][0]["belt"]["item_id"] = body["items"][0]["id"]             # a zone is not a belt
    refused = client.put(f"{url}/draft", json=body)
    assert refused.status_code == 422 and "conveyor" in refused.text
