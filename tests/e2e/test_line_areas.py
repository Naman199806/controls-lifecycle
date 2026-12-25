"""E2E (brief 340): a long line is split into areas by its owner. From zero: a tenant, a line of 14 machines, a published
layout, then the areas the owner approves, read back through the API both maps use, after a new machine joins.

Run: STORE_TEST_DATABASE_URL=... pytest <this file>. Synthetic data only.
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


def test_the_owner_approves_the_areas_of_a_long_line(client):
    plant = client.post("/plants", json={"name": "Sample Juice Co. (areas)"}).json()["id"]
    line = client.post(f"/plants/{plant}/lines", json={"name": "Bottling line 1"}).json()["id"]
    machines = [client.post(f"/lines/{line}/machines", json={"name": f"Sample machine {n}"}).json()["id"]
                for n in range(1, 15)]
    items = [{"id": str(uuid.uuid4()), "kind": "machine", "machine_id": m,
              "footprint": [[i * 2000, 0], [i * 2000 + 1000, 0], [i * 2000 + 1000, 1000], [i * 2000, 1000]]}
             for i, m in enumerate(machines)]
    links = [{"id": str(uuid.uuid4()), "from_item": a["id"], "to_item": b["id"]} for a, b in zip(items, items[1:])]
    draft = client.put(f"/lines/{line}/layout/draft",
                       json={"width_mm": 30000, "depth_mm": 5000, "items": items, "links": links}).json()
    assert client.post(f"/lines/{line}/layout/versions/{draft['layout']['version']}/publish").status_code == 200

    assert client.get(f"/lines/{line}/areas").json()["areas"] == []        # a suggestion is never stored
    areas = [{"id": "a1", "name": "Filling", "machine_ids": machines[:7]},
             {"id": "a2", "name": "Packing", "machine_ids": machines[7:]}]
    saved = client.put(f"/lines/{line}/areas", json={"areas": areas})
    assert saved.status_code == 200, saved.text
    got = client.get(f"/lines/{line}/areas").json()
    assert [a["name"] for a in got["areas"]] == ["Filling", "Packing"] and got["approved_at"]
    assert client.post(f"/lines/{line}/machines", json={"name": "Sample machine 15"}).status_code < 300
    assert client.get(f"/lines/{line}/areas").json()["areas"] == got["areas"]
