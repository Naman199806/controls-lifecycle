"""Coverage for api.routes.rounds (brief 267). No Postgres: the rounds repo and the document store are fakes."""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

import store
from store.errors import StoreInvalidInput, StoreNotFound

from api.routes import rounds as routes
from cov267_api_helpers import READ, WRITE, client_for, install_session
from v3_harness import TENANT_B, USER_B, principal

SEC, PLANT, LINE = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
REF = "floor-photo-" + "a" * 32 + ".png"
T0 = "2026-12-01T06:00:00+00:00"


def _png() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, "PNG")
    return buf.getvalue()


class Docs:
    """Per-tenant byte store keyed like the real one: another tenant's ref finds nothing."""

    def __init__(self, fail_put=False):
        self.blobs, self.fail_put = {}, fail_put

    def get(self, key, tenant):
        return self.blobs[(tenant, key)]

    def put(self, key, tenant, data):
        if self.fail_put:
            raise OSError("disk full")
        self.blobs[(tenant, key)] = data


def _setup(monkeypatch, scopes=WRITE, **repo_methods):
    install_session(monkeypatch)
    c, who = client_for(routes.router, scopes=scopes)
    repo = MagicMock(name="rounds")
    for k, v in repo_methods.items():
        if isinstance(v, BaseException):
            getattr(repo, k).side_effect = v
        else:
            getattr(repo, k).return_value = v
    monkeypatch.setattr(routes, "_repo", lambda: repo)
    return c, who, repo


def _item(cid="client-0001", **kw):
    d = dict(client_id=cid, section_id=str(SEC), version=1, your_name="Ana", started_at=T0, finished_at=T0,
             answers={"c1": {"result": "ok"}})
    d.update(kw)
    return d


def _run(status="saved", findings=()):
    return {"status": status, "findings": list(findings)}


def _finding(photo=None):
    return dict(id=uuid.uuid4(), checkpoint_id="c1", label="Guard", ticket_id=uuid.uuid4(), ticket_number=4,
                ticket_created=True, photo_ref=photo)


def test_list_and_compliance_pass_filters_through(monkeypatch):
    c, _, repo = _setup(monkeypatch, scopes=READ, list_rounds={"teams": [], "rounds": []},
                        compliance={"days": 7, "rounds": [], "teams": [], "trends": []})
    assert c.get(f"/plants/{PLANT}/rounds", params={"line_id": str(LINE)}).json() == {"teams": [], "rounds": []}
    assert repo.list_rounds.call_args.kwargs == {"line_id": LINE}
    r = c.get(f"/plants/{PLANT}/rounds/compliance", params={"days": 7})
    assert r.status_code == 200 and repo.compliance.call_args.kwargs == {"line_id": None, "days": 7}
    assert c.get(f"/plants/{PLANT}/rounds/compliance", params={"days": 0}).status_code == 422
    assert c.get(f"/plants/{PLANT}/rounds/compliance", params={"days": 91}).status_code == 422
    assert c.get("/plants/nope/rounds").status_code == 422


def test_unknown_plant_is_404(monkeypatch):
    c, _, _ = _setup(monkeypatch, scopes=READ, list_rounds=StoreNotFound("plant not found"))
    r = c.get(f"/plants/{PLANT}/rounds")
    assert r.status_code == 404


def test_set_schedule_ok_404_and_422(monkeypatch):
    sched = {"frequency": "daily", "team_id": None, "tz": "UTC"}
    c, _, repo = _setup(monkeypatch, set_schedule=sched)
    assert c.put(f"/rounds/{SEC}/schedule", json={"frequency": "daily"}).json() == sched
    assert repo.set_schedule.call_args.kwargs == {"frequency": "daily", "team_id": None, "tz": "UTC"}
    assert c.put(f"/rounds/{SEC}/schedule", json={"frequency": "hourly"}).status_code == 422
    assert c.put(f"/rounds/{SEC}/schedule", json={"frequency": "daily", "tz": ""}).status_code == 422
    repo.set_schedule.side_effect = StoreNotFound("section not found")
    assert c.put(f"/rounds/{SEC}/schedule", json={"frequency": "shift"}).status_code == 404


def test_sync_saved_duplicate_rejected_in_one_batch(monkeypatch):
    f = _finding()
    c, _, repo = _setup(monkeypatch)
    repo.record_run.side_effect = [_run("saved", [f]), _run("duplicate"), StoreInvalidInput("version is stale")]
    body = {"items": [_item("client-0001"), _item("client-0002"), _item("client-0003")]}
    out = c.post("/rounds/sync", json=body).json()["results"]
    assert [x["status"] for x in out] == ["saved", "duplicate", "rejected"]
    assert out[0]["tickets"][0]["number"] == 4 and out[0]["tickets"][0]["created"] is True
    assert out[2]["error"] == "version is stale"


def test_sync_naive_times_are_read_as_utc_and_blank_name_is_operator(monkeypatch):
    c, _, repo = _setup(monkeypatch, record_run=_run())
    naive = "2026-12-01T06:00:00"
    r = c.post("/rounds/sync", json={"items": [_item(your_name="  ", started_at=naive, finished_at=naive,
                                                      period_start=naive)]})
    assert r.status_code == 200
    kw = repo.record_run.call_args.kwargs
    assert kw["started_at"].tzinfo == timezone.utc and kw["period_start"].tzinfo == timezone.utc
    assert kw["by"][1] == "Operator" and kw["answers"] == {"c1": {"result": "ok"}}


def test_sync_validation(monkeypatch):
    c, _, repo = _setup(monkeypatch, record_run=_run())
    assert c.post("/rounds/sync", json={"items": []}).status_code == 422
    assert c.post("/rounds/sync", json={"items": [_item()] * 51}).status_code == 422
    assert c.post("/rounds/sync", json={"items": [_item(client_id="short")]}).status_code == 422
    assert c.post("/rounds/sync", json={"items": [_item(version=0)]}).status_code == 422
    assert c.post("/rounds/sync", json={"items": [_item(answers={"c1": {"result": "maybe"}})]}).status_code == 422
    bad = c.post("/rounds/sync", json={"items": [_item(answers={"c1": {"photo_ref": "../../etc/passwd"}})]})
    assert bad.status_code == 422 and "photo_ref" in bad.text
    repo.record_run.assert_not_called()


def test_sync_attaches_finding_photo_to_ticket(monkeypatch):
    docs = Docs()
    p = principal(scopes=WRITE)
    docs.blobs[(str(p.tenant_id), REF)] = _png()
    monkeypatch.setattr(routes, "_docs", lambda: docs)
    upload = MagicMock()
    monkeypatch.setattr(store.tickets, "record_upload", upload)
    f = _finding(photo=REF)
    c, _, repo = _setup(monkeypatch, record_run=_run("saved", [f]))
    r = c.post("/rounds/sync", json={"items": [_item(answers={"c1": {"result": "not_ok", "photo_ref": REF}})]})
    assert r.status_code == 200 and r.json()["results"][0]["status"] == "saved"
    kw = upload.call_args.kwargs
    assert kw["upload_id"] == f"round-{f['id']}" and kw["preview_key"].endswith("-preview.jpg")
    assert kw["storage_key"].startswith(f"tickets/{p.tenant_id}/{f['ticket_id']}/")
    assert len(docs.blobs) == 3                   # the original, its copy and the preview


def test_sync_photo_gone_or_storage_down_never_blocks_the_ticket(monkeypatch):
    upload = MagicMock()
    monkeypatch.setattr(store.tickets, "record_upload", upload)
    f = _finding(photo=REF)
    c, who, _ = _setup(monkeypatch, record_run=_run("saved", [f]))
    body = {"items": [_item(answers={"c1": {"result": "not_ok", "photo_ref": REF}})]}
    monkeypatch.setattr(routes, "_docs", lambda: Docs())                         # nothing stored: get() raises
    assert c.post("/rounds/sync", json=body).json()["results"][0]["status"] == "saved"
    docs = Docs(fail_put=True)
    docs.blobs[(str(who.current.tenant_id), REF)] = _png()
    monkeypatch.setattr(routes, "_docs", lambda: docs)                           # put() raises
    assert c.post("/rounds/sync", json=body).json()["results"][0]["status"] == "saved"
    upload.assert_not_called()


def test_attach_photo_ignores_a_ref_that_is_not_ours(monkeypatch):
    called = MagicMock()
    monkeypatch.setattr(routes, "_docs", called)
    routes._attach_photo(principal(), object(), _finding(photo="evil.png"), (uuid.uuid4(), "x"))
    routes._attach_photo(principal(), object(), _finding(photo=None), (uuid.uuid4(), "x"))
    called.assert_not_called()


def test_attach_photo_non_image_bytes_keep_no_preview(monkeypatch):
    docs = Docs()
    p = principal()
    docs.blobs[(str(p.tenant_id), REF)] = b"not an image"
    monkeypatch.setattr(routes, "_docs", lambda: docs)
    upload = MagicMock()
    monkeypatch.setattr(store.tickets, "record_upload", upload)
    routes._attach_photo(p, object(), _finding(photo=REF), (uuid.uuid4(), "x"))
    assert upload.call_args.kwargs["preview_key"] is None


def test_link_trend_204_404_and_validation(monkeypatch):
    c, _, repo = _setup(monkeypatch, link_trend=None)
    tid = uuid.uuid4()
    r = c.post("/rounds/trends/link", json={"section_id": str(SEC), "checkpoint_id": "c1", "ticket_id": str(tid)})
    assert r.status_code == 204 and repo.link_trend.call_args.kwargs["ticket_id"] == tid
    assert c.post("/rounds/trends/link", json={"section_id": str(SEC), "checkpoint_id": ""}).status_code == 422
    assert c.post("/rounds/trends/link", json={"checkpoint_id": "c1"}).status_code == 422
    repo.link_trend.side_effect = StoreNotFound("ticket not found")
    assert c.post("/rounds/trends/link", json={"section_id": str(SEC), "checkpoint_id": "c1"}).status_code == 404


def test_photo_preview_raw_bad_ref_and_cross_tenant(monkeypatch):
    c, who, _ = _setup(monkeypatch, scopes=READ)
    docs = Docs()
    docs.blobs[(str(who.current.tenant_id), REF)] = _png()
    docs.blobs[(str(who.current.tenant_id), "floor-photo-" + "b" * 32 + ".jpg")] = b"\xff\xd8 raw"
    monkeypatch.setattr(routes, "_docs", lambda: docs)
    big = c.get(f"/rounds/photos/{REF}").json()["data_url"]
    assert big.startswith("data:image/jpeg;base64,")                              # re-encoded preview
    raw = c.get("/rounds/photos/floor-photo-" + "b" * 32 + ".jpg").json()["data_url"]
    assert raw.startswith("data:image/jpeg;base64,")
    assert c.get("/rounds/photos/not-a-photo").status_code == 404
    assert c.get("/rounds/photos/" + "x" * 81).status_code == 422
    assert c.get("/rounds/photos/floor-photo-" + "c" * 32 + ".png").status_code == 404      # nothing stored
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=READ)
    assert c.get(f"/rounds/photos/{REF}").status_code == 404                      # tenant B cannot read A's photo


def test_photo_data_url_for_a_non_image_keeps_its_type(monkeypatch):
    c, who, _ = _setup(monkeypatch, scopes=READ)
    docs = Docs()
    docs.blobs[(str(who.current.tenant_id), REF)] = b"plain bytes"
    monkeypatch.setattr(routes, "_docs", lambda: docs)
    assert c.get(f"/rounds/photos/{REF}").json()["data_url"].startswith("data:image/png;base64,")


def test_docs_and_repo_accessors_resolve_real_modules():
    from store import rounds
    assert routes._repo() is rounds
    assert callable(routes._docs)
