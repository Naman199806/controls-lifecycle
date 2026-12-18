"""Coverage for api.routes.machine_record (brief 267). No Postgres: store.machine_record is a mock repo."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace as N

from store.errors import StoreInvalidInput, StoreNotFound

from api.routes import machine_record as routes
from cov267_api_helpers import READ, WRITE, client_for, install_session, repo
from v3_harness import TENANT_B, USER_B, principal

MID, DID, FID = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _record(**kw):
    d = dict(machine_id=MID, vendor="ACME", model="P1", catalog_number="1756-L61", serial_number="SN1", year_built=2018,
             voltage="480V", controller="CLX", firmware="20.1", contacts=[{"role": "oem", "name": "Bo"}], notes="n",
             updated_by_name="Ana", updated_at=NOW,
             documents=[N(id=DID, kind="manual", title="Manual", link=None, reference="shelf 3", added_by_name="Ana",
                          created_at=NOW)],
             fault_codes=[N(id=FID, code="E1", meaning="Overheat", usual_fix="Clean fan", source="manual p4")])
    d.update(kw)
    return N(**d)


def _client(monkeypatch, scopes=WRITE, **methods):
    install_session(monkeypatch)
    c, who = client_for(routes.router, scopes=scopes)
    return c, who, repo(monkeypatch, "machine_record", **methods)


def test_get_record_shapes_every_part(monkeypatch):
    c, _, r = _client(monkeypatch, scopes=READ, get=_record())
    b = c.get(f"/machines/{MID}/record").json()
    assert b["vendor"] == "ACME" and b["contacts"][0]["name"] == "Bo" and b["documents"][0]["reference"] == "shelf 3"
    assert b["fault_codes"][0]["usual_fix"] == "Clean fan"
    assert c.get("/machines/nope/record").status_code == 422
    r.get.side_effect = StoreNotFound("machine not found")
    assert c.get(f"/machines/{MID}/record").status_code == 404


def test_patch_sends_only_the_changed_fields(monkeypatch):
    c, _, r = _client(monkeypatch, update=_record(firmware="21.0"))
    out = c.patch(f"/machines/{MID}/record", json={"your_name": "Erin", "firmware": "21.0", "notes": None})
    assert out.status_code == 200 and out.json()["firmware"] == "21.0"
    args, kw = r.update.call_args
    assert args[2] == {"firmware": "21.0", "notes": None} and kw == {"changed_by_name": "Erin"}
    for bad in ({"year_built": 1800}, {"year_built": 2101}, {"vendor": "x" * 121}, {"contacts": [{"name": ""}]},
                {"contacts": [{"name": "a"}] * 21}, {"notes": "x" * 4001}):
        assert c.patch(f"/machines/{MID}/record", json=bad).status_code == 422, bad
    r.update.side_effect = StoreInvalidInput("serial number is already used")
    assert c.patch(f"/machines/{MID}/record", json={"serial_number": "SN1"}).status_code == 422


def test_add_and_delete_document(monkeypatch):
    c, _, r = _client(monkeypatch, add_document=None, get=_record(), remove_document=None)
    ok = c.post(f"/machines/{MID}/record/documents", json={"kind": "manual", "title": "Manual", "your_name": "Ana"})
    assert ok.status_code == 201 and ok.json()["documents"][0]["title"] == "Manual"
    assert r.add_document.call_args.kwargs["added_by_name"] == "Ana"
    for bad in ({"kind": "k" * 21, "title": "t"}, {"kind": "manual", "title": ""}, {"kind": "manual", "title": "t" * 201},
                {"title": "t"}):
        assert c.post(f"/machines/{MID}/record/documents", json=bad).status_code == 422, bad
    assert c.delete(f"/machine-record/documents/{DID}", params={"your_name": "Ana"}).status_code == 204
    assert r.remove_document.call_args.kwargs == {"changed_by_name": "Ana"}
    assert c.delete(f"/machine-record/documents/{DID}", params={"your_name": "x" * 121}).status_code == 422
    r.remove_document.side_effect = StoreNotFound("document not found")
    assert c.delete(f"/machine-record/documents/{DID}").status_code == 404


def test_fault_codes_upsert_and_delete(monkeypatch):
    c, _, r = _client(monkeypatch, upsert_fault_codes=(2, 1), get=_record(), remove_fault_code=None)
    body = {"your_name": "Ana", "items": [{"code": "E1", "meaning": "Overheat"}, {"code": "E2", "meaning": "Jam"}]}
    out = c.post(f"/machines/{MID}/record/fault-codes", json=body).json()
    assert (out["added"], out["updated"]) == (2, 1) and out["record"]["machine_id"] == str(MID)
    assert r.upsert_fault_codes.call_args.args[2][0]["code"] == "E1"
    assert c.post(f"/machines/{MID}/record/fault-codes", json={"items": []}).status_code == 422
    assert c.post(f"/machines/{MID}/record/fault-codes",
                  json={"items": [{"code": "E", "meaning": "m"}] * 501}).status_code == 422
    assert c.post(f"/machines/{MID}/record/fault-codes", json={"items": [{"code": "", "meaning": "m"}]}).status_code == 422
    assert c.delete(f"/machine-record/fault-codes/{FID}").status_code == 204
    r.upsert_fault_codes.side_effect = StoreNotFound("machine not found")
    assert c.post(f"/machines/{MID}/record/fault-codes", json=body).status_code == 404


def test_copy_from_an_identical_machine(monkeypatch):
    other = uuid.uuid4()
    c, _, r = _client(monkeypatch, copy_from=_record())
    ok = c.post(f"/machines/{MID}/record/copy", json={"source_machine_id": str(other), "your_name": "Ana"})
    assert ok.status_code == 200 and r.copy_from.call_args.args[1:] == (MID, other)
    assert c.post(f"/machines/{MID}/record/copy", json={}).status_code == 422
    r.copy_from.side_effect = StoreNotFound("source machine not found")
    assert c.post(f"/machines/{MID}/record/copy", json={"source_machine_id": str(other)}).status_code == 404


def test_changes_and_line_view(monkeypatch):
    ch = N(id=uuid.uuid4(), kind="field", field="firmware", old_value="20", new_value="21", changed_by_name="Ana",
           changed_at=NOW)
    m = N(id=MID, name="Press", criticality=3)
    c, _, r = _client(monkeypatch, scopes=READ, changes=[ch], for_line=[(m, _record())])
    got = c.get(f"/machines/{MID}/record/changes", params={"limit": 5}).json()
    assert got[0]["field"] == "firmware" and r.changes.call_args.kwargs == {"limit": 5}
    assert c.get(f"/machines/{MID}/record/changes", params={"limit": 0}).status_code == 422
    assert c.get(f"/machines/{MID}/record/changes", params={"limit": 201}).status_code == 422
    line = c.get(f"/lines/{uuid.uuid4()}/machine-records").json()
    assert line[0]["name"] == "Press" and line[0]["criticality"] == 3 and line[0]["record"]["vendor"] == "ACME"


def test_other_tenant_gets_the_stores_404(monkeypatch):
    c, who, r = _client(monkeypatch, scopes=READ)
    r.get.side_effect = lambda s, mid: (_ for _ in ()).throw(StoreNotFound("machine not found")) \
        if s.tenant_id == TENANT_B else _record()
    assert c.get(f"/machines/{MID}/record").status_code == 200
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=READ)
    assert c.get(f"/machines/{MID}/record").status_code == 404
