import pytest

from api.routes import plants as plants_routes
from api.routes import storerooms_v3
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

MISSING = "00000000-0000-0000-0000-000000000000"
CSV = b"catalog_number,qty_on_hand,bin_location\n1756-L83E,2,A1\n1756-IB16,x,A2\n"


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    client, who = make_client(plants_routes.router, storerooms_v3.router)
    pid = client.post("/plants", json={"name": "P"}).json()["id"]
    return client, who, db, pid


def _put(c, sid, data=CSV, name="spares.csv"):
    return c.put(f"/storerooms/{sid}/items", files={"file": (name, data, "text/csv")})


def test_create_storeroom_under_plant(api):
    c, _, _, pid = api
    r = c.post(f"/plants/{pid}/storerooms", json={"name": "Main"})
    assert r.status_code == 201
    assert r.json()["plant_id"] == pid and r.json()["name"] == "Main"
    assert c.post(f"/plants/{pid}/storerooms", json={"name": ""}).status_code == 422
    assert c.post(f"/plants/{MISSING}/storerooms", json={"name": "X"}).status_code == 404


def test_replace_items_from_csv(api):
    c, _, db, pid = api
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main"}).json()["id"]
    r = _put(c, sid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["items_written"] == 1
    assert len(body["rejected"]) == 1 and body["rejected"][0]["row"] >= 1
    assert len(db.tables["storeroom_item"]) == 1
    # replace, not append
    _put(c, sid)
    assert len(db.tables["storeroom_item"]) == 1


def test_replace_items_rejects_non_csv_and_missing(api):
    c, _, _, pid = api
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main"}).json()["id"]
    assert _put(c, sid, name="spares.xlsx").status_code == 415
    assert _put(c, MISSING).status_code == 404


def test_storeroom_tenant_isolation(api):
    c, who, _, pid = api
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main"}).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert _put(c, sid).status_code == 404
    assert c.post(f"/plants/{pid}/storerooms", json={"name": "X"}).status_code == 404


def test_unparseable_csv_is_422(api):
    c, _, _, pid = api
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main"}).json()["id"]
    assert _put(c, sid, data=b"foo,bar\n1,2\n").status_code == 422
