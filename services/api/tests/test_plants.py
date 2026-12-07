import pytest

from api.routes import plants as plants_routes
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal


@pytest.fixture
def api(monkeypatch):
    install_fake_store(monkeypatch)
    client, who = make_client(plants_routes.router)
    return client, who


def test_create_get_list_plant(api):
    client, _ = api
    r = client.post("/plants", json={"name": "Plant 1"})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert client.get(f"/plants/{pid}").json()["name"] == "Plant 1"
    page = client.get("/plants").json()
    assert [p["id"] for p in page["items"]] == [pid]
    assert page["next_cursor"] is None


def test_plant_name_validation(api):
    client, _ = api
    assert client.post("/plants", json={"name": ""}).status_code == 422


def test_pagination(api):
    client, _ = api
    for i in range(3):
        client.post("/plants", json={"name": f"P{i}"})
    first = client.get("/plants", params={"limit": 2}).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = client.get("/plants", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    assert client.get("/plants", params={"limit": 500}).status_code == 422


def test_missing_plant_404_and_bad_uuid_422(api):
    client, _ = api
    r = client.get("/plants/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404
    assert client.get("/plants/not-a-uuid").status_code == 422


def test_tenant_isolation(api):
    client, who = api
    pid = client.post("/plants", json={"name": "A's"}).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get(f"/plants/{pid}").status_code == 404
    assert client.get("/plants").json()["items"] == []
    assert client.post(f"/plants/{pid}/lines", json={"name": "L"}).status_code == 404


def test_lines_under_plant(api):
    client, _ = api
    pid = client.post("/plants", json={"name": "P"}).json()["id"]
    r = client.post(f"/plants/{pid}/lines", json={"name": "Line 1"})
    assert r.status_code == 201 and r.json()["plant_id"] == pid
    other = client.post("/plants", json={"name": "Q"}).json()["id"]
    client.post(f"/plants/{other}/lines", json={"name": "Line 2"})
    names = [x["name"] for x in client.get(f"/plants/{pid}/lines").json()["items"]]
    assert names == ["Line 1"]


def test_ownerless_principal_403(api):
    client, who = api
    who.current = principal(user=None)
    assert client.get("/plants").status_code == 403
