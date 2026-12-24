"""Brief 331: the API takes a release's file, keeps it exactly as it was signed and serves it to the plant's collector
key only, with resume. SAMPLE data; the fleet store is the stand-in from test_collector_fleet_routes."""
from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from jobqueue.documents import LocalDocumentStore, configure_documents
from store import collector_fleet as real

from api.core.auth import Principal
from api.routes import collector_releases
from test_collector_fleet_routes import ADMIN, KEY, OTHER, STAFF, TECH, checkin, make_api

BODY = bytes(range(256)) * 40                       # 10 240 bytes: three parts of 4 096
PART = 4096
VERSION = "1.1.0"
OTHER_KEY = Principal("service", str(uuid.uuid4()), str(OTHER), frozenset({"ingest:write"}))
FILE = f"/collector/releases/{VERSION}/collector.exe"


def offer(version=VERSION, body=BODY):
    doc = {"version": version, "url": f"https://api.example.test/collector/releases/{version}/collector.exe",
           "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)}
    return {"manifest": json.dumps(doc), "signature": "sample"}


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(real, "FILE_PART_BYTES", PART)
    configure_documents(LocalDocumentStore(tmp_path / "documents"))
    yield make_api(collector_releases.router)
    configure_documents(None)


def parts(body=BODY):
    return [body[i:i + PART] for i in range(0, len(body), PART)]


def upload(client, body=BODY, version=VERSION):
    last = None
    for n, chunk in enumerate(parts(body)):
        last = client.put(f"/collector-fleet/releases/{version}/file/{n}", content=chunk,
                          headers={"Content-Type": "application/octet-stream"})
        if last.status_code != 200:
            break
    return last


def publish(as_, **over):
    """A release on a canary collector's ring, its file not yet uploaded."""
    cid = checkin(as_(KEY)).json()["collector_id"]
    as_(STAFF).put(f"/collector-fleet/{cid}/ring", json={"ring": "canary"})
    assert as_(STAFF).post("/collector-fleet/releases", json=offer(**over)).status_code == 201
    return cid


def listed(as_):
    return as_(STAFF).get("/collector-fleet/releases").json()["items"][0]


def latest(client, site="Sample line"):
    return client.get("/collector/releases/latest", params={"site": site})


def test_nothing_is_offered_until_the_whole_signed_file_is_here(api):
    _, as_ = api
    publish(as_)
    assert listed(as_)["file_ready"] is False and listed(as_)["hosted"] is True
    assert checkin(as_(KEY)).json()["release"] is None
    assert latest(as_(KEY)).status_code == 204
    assert as_(KEY).get(FILE).status_code == 404
    assert as_(STAFF).put(f"/collector-fleet/releases/{VERSION}/file/0", content=parts()[0]).status_code == 200
    assert checkin(as_(KEY)).json()["release"] is None
    assert upload(as_(STAFF)).json()["items"][0]["file_ready"] is True
    assert checkin(as_(KEY)).json()["release"] == offer()
    assert latest(as_(KEY)).json() == offer()                          # byte for byte what was signed


def test_a_file_that_is_not_the_signed_one_is_not_kept(api):
    _, as_ = api
    publish(as_)
    r = upload(as_(STAFF), BODY[:-1] + b"X")
    assert r.status_code == 422 and "does not match the signed manifest" in r.json()["error"]["message"]
    assert listed(as_)["file_ready"] is False
    assert upload(as_(STAFF)).status_code == 200                       # and the right one can follow


def test_parts_must_be_whole_and_in_order_and_a_stored_file_never_changes(api):
    _, as_ = api
    publish(as_)
    put = lambda n, b: as_(STAFF).put(f"/collector-fleet/releases/{VERSION}/file/{n}", content=b)  # noqa: E731
    assert put(1, parts()[1]).status_code == 409                       # part 0 first
    assert put(0, b"short").status_code == 422
    assert put(9, b"x").status_code == 422
    assert put(0, parts()[0] + b"x").status_code == 413
    assert upload(as_(STAFF)).status_code == 200
    assert put(0, b"z" * PART).status_code == 409
    assert as_(KEY).get(FILE).content == BODY


def test_only_staff_upload_and_only_this_plants_collector_key_downloads(api):
    _, as_ = api
    publish(as_)
    for p in (ADMIN, TECH, KEY):
        assert as_(p).put(f"/collector-fleet/releases/{VERSION}/file/0", content=parts()[0]).status_code == 403
    upload(as_(STAFF))
    assert as_(KEY).get(FILE).status_code == 200
    for p in (ADMIN, TECH):                                            # a signed-in person is not a collector
        assert as_(p).get(FILE).status_code == 403 and latest(as_(p)).status_code == 403
    assert as_(OTHER_KEY).get(FILE).status_code == 404                 # another company has no collector offered it
    assert latest(as_(OTHER_KEY)).status_code == 204
    assert latest(as_(KEY), "Never checked in").status_code == 204


def test_a_cut_download_resumes_where_it_stopped(api):
    _, as_ = api
    publish(as_)
    upload(as_(STAFF))
    whole = as_(KEY).get(FILE)
    assert whole.headers["accept-ranges"] == "bytes" and whole.headers["content-length"] == str(len(BODY))
    rest = as_(KEY).get(FILE, headers={"Range": "bytes=5000-"})
    assert rest.status_code == 206 and rest.content == BODY[5000:]
    assert rest.headers["content-range"] == f"bytes 5000-{len(BODY) - 1}/{len(BODY)}"
    middle = as_(KEY).get(FILE, headers={"Range": "bytes=4000-4200"})
    assert middle.status_code == 206 and middle.content == BODY[4000:4201]
    beyond = as_(KEY).get(FILE, headers={"Range": f"bytes={len(BODY)}-"})
    assert beyond.status_code == 416 and beyond.headers["content-range"] == f"bytes */{len(BODY)}"
    for junk in ("bytes=-5", "bytes=1-2,4-5", "lines=1-"):
        assert as_(KEY).get(FILE, headers={"Range": junk}).status_code == 200   # not a range we do: the whole file


def test_pausing_a_release_or_a_collector_stops_offer_and_download_until_resumed(api):
    store, as_ = api
    cid = publish(as_)
    upload(as_(STAFF))

    def offered():
        return (checkin(as_(KEY)).json()["release"] is not None, as_(KEY).get(FILE).status_code,
                latest(as_(KEY)).status_code)

    def row():
        return as_(ADMIN).get("/collector-fleet").json()["items"][0]

    assert offered() == (True, 200, 200) and row()["offered_version"] == VERSION
    assert as_(STAFF).post(f"/collector-fleet/releases/{VERSION}/pause").json()["items"][0]["paused"] is True
    assert offered() == (False, 404, 204) and row()["offered_version"] is None
    assert as_(STAFF).post(f"/collector-fleet/releases/{VERSION}/resume").status_code == 200
    assert offered() == (True, 200, 200)

    r = as_(ADMIN).put(f"/collector-fleet/{cid}/updates", json={"paused": True})    # the plant's own admin
    assert r.status_code == 200 and r.json()["collector"]["updates_paused"] is True
    assert offered() == (False, 404, 204) and row()["offered_version"] is None
    as_(ADMIN).put(f"/collector-fleet/{cid}/updates", json={"paused": False})
    assert offered() == (True, 200, 200)
    for p in (TECH, KEY):
        assert as_(p).put(f"/collector-fleet/{cid}/updates", json={"paused": True}).status_code == 403
    assert as_(ADMIN).post(f"/collector-fleet/releases/{VERSION}/pause").status_code == 403
    theirs = store.add(tenant=OTHER, site="Elsewhere")
    assert as_(ADMIN).put(f"/collector-fleet/{theirs}/updates", json={"paused": True}).status_code == 404


def test_a_stable_collector_gets_nothing_while_the_release_is_on_canaries(api):
    _, as_ = api
    cid = publish(as_)
    upload(as_(STAFF))
    as_(STAFF).put(f"/collector-fleet/{cid}/ring", json={"ring": "stable"})
    assert as_(KEY).get(FILE).status_code == 404 and latest(as_(KEY)).status_code == 204
    as_(STAFF).put(f"/collector-fleet/{cid}/ring", json={"ring": "canary"})
    as_(STAFF).post(f"/collector-fleet/releases/{VERSION}/halt")
    assert as_(KEY).get(FILE).status_code == 404
