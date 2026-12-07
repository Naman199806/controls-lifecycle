"""Load-test data generator: shapes, request bodies, the 2,000-module L5X, JWTs, and a small DB seed."""
from __future__ import annotations

import base64
import json
import os
import random
import uuid

import pytest

from parser import parse_l5x
from tests.load import datagen
from tests.load.datagen import Spec


def test_full_spec_is_about_100k_devices():
    spec = Spec()
    machines = spec.tenants * spec.plants * spec.lines_per_plant * spec.machines_per_line
    assert machines == 10 * 3 * 30
    assert 95_000 <= spec.total_devices <= 105_000


def test_machine_devices_are_unique_and_vendor_named():
    devs = datagen.machine_devices(random.Random(1), 110)
    assert len(devs) == 110 and len({d.name for d in devs}) == 110
    assert devs[0].is_controller and sum(d.is_controller for d in devs) == 1
    assert {d.vendor for d in devs} == {"Rockwell Automation"}


def test_storeroom_items_mix_matches_and_filler():
    items = datagen.storeroom_items(random.Random(2), 5000)
    assert len(items) == 5000
    catalog = {b for b, _ in datagen.CATALOG}
    hits = [i for i in items if i.catalog_number in catalog]
    assert 500 < len(hits) < 1500  # enough overlap for coverage to do real matching work


def test_l5x_document_parses_to_2000_modules():
    doc = datagen.l5x_document(2000, random.Random(3))
    result = parse_l5x(doc.encode())
    assert len(result.devices) == 2000


def test_risk_body_has_300_valid_items():
    body = datagen.risk_body(datagen.machine_devices(random.Random(4), 300), random.Random(5))
    assert len(body["items"]) == 300
    from rules.risk import LIFECYCLE_STATUSES
    assert {i["lifecycle_status"] or "unknown" for i in body["items"]} <= set(LIFECYCLE_STATUSES)


def test_jwt_is_supabase_shaped_and_verifies():
    tok = datagen.mint_jwt("s3cret", "u-1", "t-1", ["plant:read"])
    h, c, sig = tok.split(".")
    claims = json.loads(base64.urlsafe_b64decode(c + "=" * (-len(c) % 4)))
    assert claims["sub"] == "u-1" and claims["aud"] == "authenticated"
    assert claims["app_metadata"] == {"tenant_id": "t-1", "scopes": ["plant:read"]}
    from api.core.auth import AuthConfig, _check_claims, _decode_hs256, _principal_from_claims
    decoded = _decode_hs256(tok, "s3cret")
    _check_claims(decoded, AuthConfig(jwt_secret="s3cret"))
    assert _principal_from_claims(decoded).tenant_id == "t-1"


# ---- database --------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set (a throwaway database you own)")
    from store import make_engine
    from tests.load.localdb import migrate, sqlalchemy_url
    migrate(url)
    eng = make_engine(sqlalchemy_url(url))
    yield eng
    eng.dispose()


def test_small_seed_writes_through_rls_and_isolates_tenants(engine, tmp_path, monkeypatch):
    monkeypatch.setattr(datagen, "_NS", uuid.uuid4())  # fresh tenants on a reused database
    spec = Spec(tenants=2, plants=1, lines_per_plant=1, machines_per_line=2, devices_per_machine=12,
                heavy_machine_devices=30, storeroom_items=50)
    out = datagen.seed(engine, spec, "s3cret", log=lambda *_: None)
    path = datagen.write_outputs(out, spec, tmp_path)
    manifest = json.loads(path.read_text())
    assert len(manifest["tenants"]) == 2
    assert (tmp_path / "ingest_2000.L5X").stat().st_size > 100_000

    from store import StoreNotFound, devices, machines, tenant_session
    a, b = out
    a_machine = a.plants[0]["lines"][0]["machines"][0]["id"]
    with tenant_session(engine, a.tenant_id, a.user_id) as s:
        assert machines.get(s, uuid.UUID(a_machine))
        page = devices.list_by_machine(s, uuid.UUID(a.heavy_machine_id), limit=200)
        assert len(page.items) == 30
    with tenant_session(engine, b.tenant_id, b.user_id) as s, pytest.raises(StoreNotFound):
        machines.get(s, uuid.UUID(a_machine))
