"""Floor app routes (brief 110) over an in-memory store stand-in. The real store and RLS are covered by
packages/store/tests/test_machine_tags_db.py and tests/test_floor_db.py. The router is mounted on a local app
here; registration in api.main is an integration note for the lead."""
from __future__ import annotations

import re
import uuid
from types import SimpleNamespace

import pytest
from parser.core import clean_image

import store.machine_tags as real
from api.routes import floor as floor_routes
from api.routes import machines as machines_routes
from api.routes import plants as plants_routes
from floor_fake import install_fake_machine_tags
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

NOW = "2026-12-08T09:30:00Z"
BASE = "https://floor.example.com"
PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82')  # a real 2x2 picture: a broken one is refused


@pytest.fixture
def api(monkeypatch, tmp_path):
    from jobqueue import LocalDocumentStore, configure_documents

    db = install_fake_store(monkeypatch)
    fake = install_fake_machine_tags(monkeypatch, db)
    configure_documents(LocalDocumentStore(tmp_path))
    client, who = make_client(plants_routes.router, machines_routes.router, floor_routes.router)
    yield client, who, fake
    configure_documents(None)


def line_with(client, names):
    pid = client.post("/plants", json={"name": "Plant"}).json()["id"]
    lid = client.post(f"/plants/{pid}/lines", json={"name": "Line 4"}).json()["id"]
    mids = [client.post(f"/lines/{lid}/machines", json={"name": n}).json()["id"] for n in names]
    return lid, mids


def entry(mid, **kw):
    return {"client_id": str(uuid.uuid4()), "machine_id": mid, "logged_at": NOW, **kw}


def pages(pdf: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf))


def test_layout_is_two_by_five_and_urls_carry_only_the_token():
    tags = [SimpleNamespace(machine_name=f"M{i}", token=f"tok{i:019d}") for i in range(11)]
    cells = floor_routes.layout_labels(tags, BASE + "/")
    assert [(c.page, c.row, c.col) for c in cells[:3]] == [(0, 0, 0), (0, 0, 1), (0, 1, 0)]
    assert (cells[9].page, cells[9].row, cells[9].col) == (0, 4, 1)
    assert (cells[10].page, cells[10].row, cells[10].col) == (1, 0, 0)
    assert cells[0].url == f"{BASE}/floor/t/tok0000000000000000000"


def test_print_labels_pdf_then_resolve_revoke_reprint(api):
    client, _, fake = api
    names = [f"Machine {i:02d}" for i in range(11)]
    lid, mids = line_with(client, names)
    r = client.post(f"/lines/{lid}/floor/labels.pdf", json={"base_url": BASE})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert pages(r.content) == 2 and r.headers["x-labels"] == "11"
    assert 'filename="labels-Line-4.pdf"' in r.headers["content-disposition"]
    tags = client.get(f"/lines/{lid}/floor/tags").json()["items"]
    assert [t["machine_name"] for t in tags] == names and all(t["printed_at"] for t in tags)
    for t in tags:                                          # no ids in the label URL
        assert t["machine_id"] not in floor_routes.scan_url(BASE, t["token"])

    got = client.get(f"/floor/resolve/{tags[0]['token']}")
    assert got.status_code == 200 and got.json()["machine_id"] == mids[0] and got.json()["line_id"] == lid

    r = client.post(f"/floor/tags/{tags[0]['id']}/revoke")
    assert r.status_code == 200 and r.json()["revoked"] is True
    gone = client.get(f"/floor/resolve/{tags[0]['token']}")
    assert gone.status_code == 404 and "revoked" in gone.json()["error"]["message"]
    assert client.post(f"/floor/tags/{tags[0]['id']}/revoke").status_code == 409

    client.post(f"/lines/{lid}/floor/labels.pdf", json={"base_url": BASE, "machine_ids": [mids[0]]})
    new = client.get(f"/lines/{lid}/floor/tags").json()["items"][0]
    assert new["machine_id"] == mids[0] and new["token"] != tags[0]["token"]
    again = client.post(f"/machines/{mids[1]}/floor/tag/reissue").json()
    assert again["token"] != tags[1]["token"]
    assert client.get(f"/floor/resolve/{tags[1]['token']}").status_code == 404


def test_labels_need_a_web_address_and_machines(api):
    client, _, _ = api
    lid, _ = line_with(client, [])
    assert client.post(f"/lines/{lid}/floor/labels.pdf", json={"base_url": BASE}).status_code == 422
    lid, _ = line_with(client, ["Press"])
    assert client.post(f"/lines/{lid}/floor/labels.pdf", json={"base_url": "javascript:alert(1)"}).status_code == 422
    assert client.post(f"/lines/{lid}/floor/labels.pdf", json={}).status_code == 422
    r = client.post(f"/lines/{lid}/floor/labels.pdf", json={}, headers={"Origin": BASE})
    assert r.status_code == 200


def test_other_tenant_cannot_resolve_print_or_read(api):
    client, who, _ = api
    lid, mids = line_with(client, ["Press"])
    client.post(f"/lines/{lid}/floor/labels.pdf", json={"base_url": BASE})
    tag = client.get(f"/lines/{lid}/floor/tags").json()["items"][0]
    log = client.post("/floor/sync", json={"logs": [entry(mids[0], note="mine")]}).json()["accepted"][0]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get(f"/floor/resolve/{tag['token']}").status_code == 404
    assert client.post(f"/lines/{lid}/floor/labels.pdf", json={"base_url": BASE}).status_code == 404
    assert client.post(f"/floor/tags/{tag['id']}/revoke").status_code == 404
    assert client.get(f"/machines/{mids[0]}/floor/card").status_code == 404
    assert client.get(f"/machines/{mids[0]}/floor/logs").status_code == 404
    assert client.get(f"/floor/logs/{log['id']}/photo").status_code == 404
    assert client.post("/floor/sync", json={"logs": [entry(mids[0], note="theirs")]}).status_code == 404


def test_card_shows_what_the_store_found(api):
    client, _, fake = api
    _, mids = line_with(client, ["Press"])
    fake.extras[mids[0]] = {
        "faults": [real.Fault(id=uuid.uuid4(), title="E-stop fault", status="open", severity=1, fault_code="F12",
                              started_at=real.datetime(2026, 12, 8, tzinfo=real.timezone.utc))],
        "spares": [real.Spare(catalog_number="1756-OB16E", series="B", raw_catalog_number="1756-OB16E/B",
                              installed=2, on_shelf=3, locations=[("Main stores", "A-12")])],
        "sops": [real.SopRef(id=uuid.uuid4(), title="Change the output card", kind="sop", fault_code=None, version=2)],
    }
    c = client.get(f"/machines/{mids[0]}/floor/card").json()
    assert c["machine"]["name"] == "Press" and c["machine"]["line_name"] == "Line 4"
    assert c["open_faults"][0]["fault_code"] == "F12"
    assert c["spares"][0] == {"catalog_number": "1756-OB16E", "series": "B", "raw_catalog_number": "1756-OB16E/B",
                              "installed": 2, "on_shelf": 3, "locations": [{"storeroom": "Main stores", "bin": "A-12"}]}
    assert c["sops"][0]["title"] == "Change the output card" and c["fixes"] == [] and c["fetched_at"]


def test_sync_batch_with_duplicate_and_conflict(api):
    client, _, _ = api
    _, mids = line_with(client, ["Press"])
    a = entry(mids[0], note="Replaced the sensor", minutes=25,
              parts_used=[{"catalog_number": "872C-D3NP12-D4", "quantity": 1}])
    b = entry(mids[0], voice_text="Belt was loose, tightened it")
    r = client.post("/floor/sync", json={"logs": [a, b]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert len(out["accepted"]) == 2 and out["duplicates"] == [] and out["conflicts"] == []
    first = next(x for x in out["accepted"] if x["client_id"] == a["client_id"])
    assert first["stock_status"] == "proposed" and first["parts_used"][0]["catalog_number"] == "872C-D3NP12-D4"

    edited = {**a, "note": "Replaced the sensor and its cable"}
    r = client.post("/floor/sync", json={"logs": [a, b, edited]}).json()
    assert sorted(r["duplicates"]) == sorted([a["client_id"], b["client_id"]]) and r["accepted"] == []
    assert len(r["conflicts"]) == 1 and r["conflicts"][0]["conflict_of"] == first["id"]
    logs = client.get(f"/machines/{mids[0]}/floor/logs").json()["items"]
    assert len(logs) == 3                               # both versions kept, nothing overwritten

    assert client.post("/floor/sync", json={"logs": [entry(mids[0])]}).status_code == 422
    assert client.post("/floor/sync", json={"logs": [entry(mids[0], note="x")] * 101}).status_code == 422
    bad_ref = entry(mids[0], photo_ref="../../etc/passwd")
    assert client.post("/floor/sync", json={"logs": [bad_ref]}).status_code == 422


def test_photo_upload_is_idempotent_and_served_with_its_log(api):
    client, _, _ = api
    _, mids = line_with(client, ["Press"])
    pid = str(uuid.uuid4())
    r = client.post("/floor/photos", files={"file": ("p.png", PNG, "image/png")}, data={"photo_id": pid})
    assert r.status_code == 201, r.text
    ref = r.json()["photo_ref"]
    assert ref == f"floor-photo-{uuid.UUID(pid).hex}.png"
    assert client.post("/floor/photos", files={"file": ("p.png", PNG, "image/png")},
                       data={"photo_id": pid}).json()["photo_ref"] == ref
    assert client.post("/floor/photos", files={"file": ("x.svg", b"<svg/>", "image/svg+xml")},
                       data={"photo_id": pid}).status_code == 422
    assert client.post("/floor/photos", files={"file": ("p.png", PNG, "image/png")},
                       data={"photo_id": "nope"}).status_code == 422
    log = client.post("/floor/sync", json={"logs": [entry(mids[0], photo_ref=ref, photo_caption="Bent bracket")]})
    x = log.json()["accepted"][0]
    assert x["photo_url"] == f"/floor/logs/{x['id']}/photo" and x["photo_caption"] == "Bent bracket"
    got = client.get(x["photo_url"])
    assert got.status_code == 200 and got.content == clean_image(PNG) and got.headers["content-type"] == "image/png"


def test_stock_proposals_need_a_person_and_change_no_stock(api):
    client, _, _ = api
    _, mids = line_with(client, ["Press"])
    r = client.post("/floor/sync", json={"logs": [
        entry(mids[0], parts_used=[{"catalog_number": "1756-OB16E/B", "quantity": 2}])]}).json()
    lid = r["accepted"][0]["id"]
    page = client.get("/floor/stock-proposals").json()
    assert [x["id"] for x in page["items"]] == [lid]
    d = client.post(f"/floor/logs/{lid}/stock-decision", json={"decision": "accepted", "note": "Counted"})
    assert d.status_code == 200 and d.json()["stock_status"] == "accepted"
    assert client.get("/floor/stock-proposals").json()["items"] == []
    assert client.post(f"/floor/logs/{lid}/stock-decision", json={"decision": "rejected"}).status_code == 409
    assert client.post(f"/floor/logs/{lid}/stock-decision", json={"decision": "maybe"}).status_code == 422

