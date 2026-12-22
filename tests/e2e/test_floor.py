"""E2E (brief 110): a line's machines -> print a sheet of QR labels -> scan one (resolve its token) -> the machine
card -> a photo and a batch of logs synced from the phone's offline queue, retried, with one conflict kept as a
second entry -> parts used wait for a person -> a lost label is revoked and reprinted.

Uses the in-memory store stand-ins (v3_harness + floor_fake) so it runs without Postgres; the real store and RLS
are covered by packages/store/tests/test_machine_tags_db.py and services/api/tests/test_floor_db.py.
"""
from __future__ import annotations

import re
import sys
import uuid
from pathlib import Path

import pytest
from parser.core import clean_image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

BASE = "https://floor.example.com"
PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82')  # a real 2x2 picture: a broken one is refused


@pytest.fixture
def client(monkeypatch, tmp_path):
    from jobqueue import LocalDocumentStore, configure_documents

    from api.routes import floor, machines, plants
    from floor_fake import install_fake_machine_tags
    from v3_harness import install_fake_store, make_client

    db = install_fake_store(monkeypatch)
    install_fake_machine_tags(monkeypatch, db)
    configure_documents(LocalDocumentStore(tmp_path))
    c, _ = make_client(plants.router, machines.router, floor.router)
    yield c
    configure_documents(None)


def test_floor_print_scan_log_offline_sync(client):
    c = client
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Body shop"}).json()["id"]
    names = [f"Station {i:02d}" for i in range(1, 13)]
    mids = {n: c.post(f"/lines/{lid}/machines", json={"name": n}).json()["id"] for n in names}

    # 1. Print labels: 12 machines -> 2 pages of 2 x 5.
    pdf = c.post(f"/lines/{lid}/floor/labels.pdf", json={"base_url": BASE})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf.content)) == 2
    tags = c.get(f"/lines/{lid}/floor/tags").json()["items"]
    assert len(tags) == 12 and len({t["token"] for t in tags}) == 12

    # 2. Scan one: the token is all the QR holds; it resolves to the machine.
    st3 = next(t for t in tags if t["machine_name"] == "Station 03")
    hit = c.get(f"/floor/resolve/{st3['token']}").json()
    assert hit["machine_id"] == mids["Station 03"] and hit["line_name"] == "Body shop"
    card = c.get(f"/machines/{hit['machine_id']}/floor/card").json()
    assert card["machine"]["name"] == "Station 03" and card["recent_logs"] == []

    # 3. Offline on the floor: a photo and three logs queue on the phone, then sync in one batch.
    photo_id = str(uuid.uuid4())
    ref = c.post("/floor/photos", files={"file": ("p.png", PNG, "image/png")}, data={"photo_id": photo_id}).json()
    queued = [
        {"client_id": str(uuid.uuid4()), "machine_id": hit["machine_id"], "logged_at": "2026-12-08T07:10:00Z",
         "photo_ref": ref["photo_ref"], "photo_caption": "Weld tip worn", "tag_id": hit["tag_id"]},
        {"client_id": str(uuid.uuid4()), "machine_id": hit["machine_id"], "logged_at": "2026-12-08T07:25:00Z",
         "voice_text": "Changed both weld tips, dressed the caps", "minutes": 35,
         "started_at": "2026-12-08T06:50:00Z", "parts_used": [{"catalog_number": "WT-16-A", "quantity": 2}]},
        {"client_id": str(uuid.uuid4()), "machine_id": hit["machine_id"], "logged_at": "2026-12-08T07:30:00Z",
         "note": "Test welds OK"},
    ]
    first = c.post("/floor/sync", json={"logs": queued}).json()
    assert len(first["accepted"]) == 3 and first["conflicts"] == []

    # 4. The response was lost; the phone retries, and meanwhile the person edited the last note offline.
    edited = {**queued[2], "note": "Test welds OK, 20 parts checked"}
    retry = c.post("/floor/sync", json={"logs": [*queued, edited]}).json()
    assert sorted(retry["duplicates"]) == sorted(q["client_id"] for q in queued)
    assert len(retry["conflicts"]) == 1
    original = next(x for x in first["accepted"] if x["client_id"] == queued[2]["client_id"])
    assert retry["conflicts"][0]["conflict_of"] == original["id"]
    logs = c.get(f"/machines/{hit['machine_id']}/floor/logs").json()["items"]
    assert sorted(x["note"] or "" for x in logs if x["client_id"] == queued[2]["client_id"]) == [
        "Test welds OK", "Test welds OK, 20 parts checked"]             # two entries, nothing overwritten
    with_photo = next(x for x in logs if x["photo_url"])
    assert c.get(with_photo["photo_url"]).content == clean_image(PNG)  # stored as cleaned (323)

    # 5. Parts used are a proposal: a person decides; no stock was written.
    prop = c.get("/floor/stock-proposals").json()["items"]
    assert [p["parts_used"][0]["catalog_number"] for p in prop] == ["WT-16-A"]
    assert c.post(f"/floor/logs/{prop[0]['id']}/stock-decision", json={"decision": "accepted"}).status_code == 200

    # 6. The label fell off: revoke it and reprint; the old sticker no longer opens anything.
    assert c.post(f"/floor/tags/{st3['id']}/revoke").json()["revoked"] is True
    assert c.get(f"/floor/resolve/{st3['token']}").status_code == 404
    c.post(f"/lines/{lid}/floor/labels.pdf", json={"base_url": BASE, "machine_ids": [mids["Station 03"]]})
    fresh = next(t for t in c.get(f"/lines/{lid}/floor/tags").json()["items"] if t["machine_name"] == "Station 03")
    assert fresh["token"] != st3["token"]
    assert c.get(f"/floor/resolve/{fresh['token']}").json()["machine_id"] == mids["Station 03"]
