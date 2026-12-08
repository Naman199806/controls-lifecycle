"""Engineering library / FMEA / DOE / machine knowledge routes (brief 106) on in-memory stores, FakeLLM only.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app. The DB-backed
repository is covered in packages/store/tests/test_library_db.py.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone

import pytest
import store
from library_fake import FakeLibrary, FakePfmea, MemDocs

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import library as routes
from store import library as real

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

SCOPES = frozenset({"plant:read", "plant:write", "ai:use", "review:write"})
PDF_A = b"%PDF-1.4 rev A synthetic"
PDF_B = b"%PDF-1.4 rev B synthetic, changed"


class FakeCad:
    """brief 83 store.cad_parts, list_parts only."""

    def __init__(self):
        self.parts = []

    def list_parts(self, s, *, machine_id=None, limit=None, **_):
        from types import SimpleNamespace
        return SimpleNamespace(items=[p for p in self.parts if p.machine_id == machine_id], next_cursor=None)


@pytest.fixture
def env(monkeypatch):
    from jobqueue.documents import configure_documents

    db = install_fake_store(monkeypatch)
    repo = FakeLibrary(db)
    pf = FakePfmea()
    monkeypatch.setattr(store, "library", repo, raising=False)
    monkeypatch.setattr(store, "pm_plans", pf, raising=False)
    monkeypatch.setattr(store, "cad_parts", FakeCad(), raising=False)
    docs = MemDocs()
    configure_documents(docs)
    client, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Body shop line 2")
    m = store.machines.create(s, line.id, "Hemming press")
    state = {"llm": None}
    client.app.dependency_overrides[routes.get_knowledge_llm] = lambda: state["llm"]
    yield client, who, repo, pf, docs, state, {"line": line, "m": m, "s": s, "db": db}
    configure_documents(None)


def upload(client, line_id, data=PDF_A, name="press-manual.pdf", **fields):
    form = {"title": "Press manual", "kind": "maintenance", "tags": "press, hydraulics", **fields}
    return client.post(f"/lines/{line_id}/library", files={"file": (name, data, "application/pdf")}, data=form)


def test_upload_revise_release_supersede_download_and_compare(env):
    client, who, *_, ids = env
    r = upload(client, ids["line"].id, machine_id=str(ids["m"].id))
    assert r.status_code == 201, r.text
    it = r.json()
    assert (it["kind"], it["scope"], it["tags"], it["latest_label"], it["latest_status"]) == (
        "maintenance", "machine", ["press", "hydraulics"], "A", "draft")
    rev_a = it["revisions"][0]
    assert rev_a["previewable"] and rev_a["size_bytes"] == len(PDF_A)
    # release needs a named approver and review:write
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    assert client.post(f"/library/revisions/{rev_a['id']}/release", json={"approver_name": "Dana"}).status_code == 403
    who.current = principal(scopes=SCOPES)
    assert client.post(f"/library/revisions/{rev_a['id']}/release", json={"approver_name": ""}).status_code == 422
    r = client.post(f"/library/revisions/{rev_a['id']}/release", json={"approver_name": "Dana Lee"})
    assert r.status_code == 200 and r.json()["current_label"] == "A"
    # rev B needs a change note
    files = {"file": ("press-manual.pdf", PDF_B, "application/pdf")}
    assert client.post(f"/library/items/{it['id']}/revisions", files=files).status_code == 422
    r = client.post(f"/library/items/{it['id']}/revisions", files=files, data={"change_note": "New seal kit"})
    assert r.status_code == 201 and r.json()["latest_label"] == "B" and r.json()["current_label"] == "A"
    rev_b = r.json()["revisions"][1]
    r = client.post(f"/library/revisions/{rev_b['id']}/release", json={"approver_name": "Sam Ortiz"})
    statuses = [(x["label"], x["status"]) for x in r.json()["revisions"]]
    assert statuses == [("A", "superseded"), ("B", "released")] and r.json()["current_label"] == "B"
    # download either revision; inline preview for PDFs
    got = client.get(f"/library/revisions/{rev_a['id']}/file")
    assert got.content == PDF_A and got.headers["content-disposition"].startswith("attachment")
    assert client.get(f"/library/revisions/{rev_b['id']}/file?inline=true").headers[
        "content-disposition"].startswith("inline")
    cmp_ = client.get(f"/library/items/{it['id']}/compare", params={"a": rev_a["id"], "b": rev_b["id"]}).json()
    assert cmp_["side_by_side"] and not cmp_["same_file"]
    assert {c["field"] for c in cmp_["changes"]} >= {"label", "sha256", "change_note", "approver_name"}
    # machine view lists it
    assert [x["id"] for x in client.get(f"/machines/{ids['m'].id}/library").json()["items"]] == [it["id"]]


def test_file_type_checks_and_filters(env):
    client, *_, ids = env
    lid = ids["line"].id
    assert upload(client, lid, data=b"MZ...", name="tool.exe").status_code == 415
    assert upload(client, lid, data=b"not a pdf", name="fake.pdf").status_code == 415
    assert upload(client, lid, kind="banana").status_code == 422
    assert upload(client, lid, data=b"ISO-10303-21;", name="finger.step", kind="design", title="Finger").status_code == 201
    assert upload(client, lid, data=b"PK\x03\x04", name="nest.xlsx", kind="fixture", title="Weld nest").status_code == 201
    upload(client, lid)
    items = client.get(f"/lines/{lid}/library").json()["items"]
    assert len(items) == 3
    designs = client.get(f"/lines/{lid}/library", params={"kind": ["design", "fixture"]}).json()["items"]
    assert {x["title"] for x in designs} == {"Finger", "Weld nest"}
    assert [x["title"] for x in client.get(f"/lines/{lid}/library", params={"q": "nest"}).json()["items"]] == [
        "Weld nest"]
    from types import SimpleNamespace
    from uuid import uuid4
    part = SimpleNamespace(id=uuid4(), title="Gripper bracket", status="approved", machine_id=ids["m"].id)
    store.cad_parts.parts.append(part)
    linked = upload(client, lid, data=b"ISO-10303-21;", name="bracket.step", kind="design", title="Bracket",
                    cad_part_id=str(part.id)).json()
    got = client.get(f"/lines/{lid}/designs").json()
    assert {x["title"] for x in got["items"]} == {"Finger", "Weld nest", "Bracket"}
    assert got["cad_parts"] == [{"id": str(part.id), "title": "Gripper bracket", "status": "approved",
                                 "machine_id": str(ids["m"].id), "href": f"/cad/{part.id}",
                                 "library_item_id": linked["id"]}]
    lay = client.get("/library/layout").json()
    assert ".dwg" in lay["extensions"] and lay["doe_fractions"]["4"] == [0, 1]


def test_zip_export_with_index(env):
    client, *_, ids = env
    lid = ids["line"].id
    it = upload(client, lid).json()
    client.post(f"/library/revisions/{it['revisions'][0]['id']}/release", json={"approver_name": "Dana"})
    client.post(f"/library/items/{it['id']}/revisions", files={"file": ("m.pdf", PDF_B, "application/pdf")},
                data={"change_note": "B"})
    r = client.get(f"/lines/{lid}/library/export.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "index.csv" in names
    files = [n for n in names if n != "index.csv"]
    assert len(files) == 1 and z.read(files[0]) == PDF_A           # the released revision's file
    index = z.read("index.csv").decode()
    assert "released" in index and "draft" in index and "Dana" in index


def test_tenant_isolation(env):
    client, who, *_, ids = env
    it = upload(client, ids["line"].id).json()
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get(f"/library/items/{it['id']}").status_code == 404
    assert client.get(f"/library/revisions/{it['revisions'][0]['id']}/file").status_code == 404
    assert client.get(f"/lines/{ids['line'].id}/library").status_code == 404
    assert client.get(f"/machines/{ids['m'].id}/knowledge").status_code == 404


ROW = {"item": "OP20 hem", "function": "Hem flange", "failure_mode": "Wavy hem", "effect": "Visible defect",
       "severity": 6, "cause": "Worn roller", "prevention_control": "PM", "occurrence": 4,
       "detection_control": "Visual", "detection": 7}


def test_fmea_edit_check_release_revision_export_import(env):
    client, who, _, pf, *_, ids = env
    lid = ids["line"].id
    r = client.post(f"/lines/{lid}/fmeas", json={"type": "pfmea", "title": "Hemming PFMEA",
                                                 "rows": [{"row": ROW}]})
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["rows"][0]["score"] == {"rpn": 168, "action_priority": "M", "complete": True}
    assert f["item_label"] == "Process step" and f["check"]["ok"]
    bad = dict(ROW, severity=9, occurrence=6, detection=7)
    r = client.put(f"/fmeas/{f['id']}", json={"rows": [{"row": ROW}, {"row": bad}]})
    assert r.json()["rows"][1]["score"]["action_priority"] == "H" and not r.json()["check"]["ok"]
    r = client.post(f"/fmeas/{f['id']}/release", json={"approver_name": "Dana"})
    assert r.status_code == 422 and "row 2" in r.json()["detail"]
    fixed = dict(bad, actions="Add roller wear gauge", owner="A. Rao", due="2027-03-01")
    client.put(f"/fmeas/{f['id']}", json={"rows": [{"row": ROW}, {"row": fixed}]})
    r = client.post(f"/fmeas/{f['id']}/release", json={"approver_name": "Dana"})
    assert r.status_code == 200 and r.json()["status"] == "released"
    assert client.put(f"/fmeas/{f['id']}", json={"rows": []}).status_code == 409
    r = client.post(f"/fmeas/{f['id']}/revisions", json={"change_note": "Add OP30"})
    assert (r.json()["revision"], r.json()["row_count"]) == ("B", 2)
    assert [h["revision"] for h in r.json()["history"]] == ["A", "B"]
    # export -> import round trip
    x = client.get(f"/fmeas/{f['id']}/export.xlsx")
    assert x.status_code == 200 and x.headers["content-type"].startswith(routes.XLSX)
    r = client.post(f"/lines/{lid}/fmeas/import", data={"type": "pfmea", "title": "Re-imported"},
                    files={"file": ("pfmea.xlsx", x.content, routes.XLSX)})
    assert r.status_code == 201, r.text
    got = r.json()
    assert got["imported"] == 2 and got["fmea"]["title"] == "Re-imported"
    assert [row["row"] for row in got["fmea"]["rows"]] == [
        real_row for real_row in [routes.rfmea.FmeaRow(**ROW).model_dump(), routes.rfmea.FmeaRow(**fixed).model_dump()]]
    assert client.post(f"/lines/{lid}/fmeas/import", files={"file": ("x.csv", b"a,b", "text/csv")}).status_code == 415


def test_pfmea_proposals_appear_as_suggestions_to_accept(env):
    client, _, _, pf, *_, ids = env
    lid = ids["line"].id
    f = client.post(f"/lines/{lid}/fmeas", json={"type": "pfmea", "title": "P"}).json()
    prop = pf.add(lid, {"process_step": "Hemming press", "failure_mode": "Roller jam (E-7)", "effect": "",
                        "severity": 6, "cause": "Bearing wear", "occurrence": 5, "detection": None,
                        "prevention_controls": [{"kind": "pm_task", "text": "Grease weekly"}],
                        "detection_controls": [], "actions": [], "justification": ""})
    pf.add(lid, {"process_step": "x"}, status="approved")
    sug = client.get(f"/fmeas/{f['id']}/suggestions").json()["items"]
    assert len(sug) == 1 and sug[0]["row"]["prevention_control"] == "Grease weekly" and not sug[0]["already_added"]
    r = client.post(f"/fmeas/{f['id']}/suggestions/{prop.id}/accept")
    assert r.status_code == 200 and r.json()["rows"][0]["source_pfmea_item_id"] == str(prop.id)
    assert client.post(f"/fmeas/{f['id']}/suggestions/{prop.id}/accept").status_code == 409
    assert client.get(f"/fmeas/{f['id']}/suggestions").json()["items"][0]["already_added"]


FILTRATION = [45, 71, 48, 65, 68, 60, 80, 65, 43, 100, 45, 104, 75, 86, 70, 96]


def test_doe_design_results_effects_and_exports(env):
    client, *_, ids = env
    body = {"title": "Hem quality", "machine_id": str(ids["m"].id), "seed": 42,
            "factors": [{"name": "Temperature", "low": 20, "high": 40, "unit": "C"},
                        {"name": "Pressure", "low": 1, "high": 2}, {"name": "Concentration", "low": 2, "high": 4},
                        {"name": "Stir rate", "low": 10, "high": 15}],
            "responses": [{"name": "Rate", "goal": "maximize"}]}
    r = client.post(f"/lines/{ids['line'].id}/does", json=body)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["design"]["runs_count"] == 16 and d["status"] == "designed" and d["process_href"].endswith("/process")
    assert client.post(f"/lines/{ids['line'].id}/does", json={**body, "fraction": 3}).status_code == 422
    half = {"Rate": {str(i + 1): [FILTRATION[i]] for i in range(8)}}
    r = client.put(f"/does/{d['id']}/results", json={"results": half})
    assert r.json()["status"] == "running" and "Rate" in r.json()["analysis_errors"]
    full = {"Rate": {str(i + 1): [v] for i, v in enumerate(FILTRATION)}}
    r = client.put(f"/does/{d['id']}/results", json={"results": full})
    a = r.json()["analysis"]["Rate"]
    assert r.json()["status"] == "analysed" and a["method"] == "lenth"
    assert {e["term"] for e in a["effects"] if e["significant"]} == {"A", "C", "D", "A:C", "A:D"}
    assert a["recommended"]["actual"]["Temperature"] == 40
    assert client.put(f"/does/{d['id']}/results", json={"results": {"Nope": {}}}).status_code == 422
    xs = client.get(f"/does/{d['id']}/runsheet.xlsx")
    assert xs.status_code == 200 and xs.content[:2] == b"PK"
    pdf = client.get(f"/does/{d['id']}/summary.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def reply(obj):
    return LLMResponse(text=json.dumps(obj), model="fake-model-1", usage=Usage(500, 100))


def test_knowledge_edit_conflict_restore_suggest_accept_export(env):
    client, who, repo, _, _, state, ids = env
    mid = ids["m"].id
    k = client.get(f"/machines/{mid}/knowledge").json()
    assert [x["section"] for x in k["sections"]] == list(real.SECTIONS) and k["links"]["manuals"].endswith("/manuals")
    r = client.put(f"/machines/{mid}/knowledge/overview", json={"body": "Hydraulic hemming press", "base_version": 0})
    assert r.json()["version"] == 1
    assert client.put(f"/machines/{mid}/knowledge/overview", json={"body": "x", "base_version": 0}).status_code == 409
    client.put(f"/machines/{mid}/knowledge/overview", json={"body": "Oops", "base_version": 1})
    r = client.post(f"/machines/{mid}/knowledge/overview/restore", json={"version": 1})
    assert (r.json()["version"], r.json()["body"]) == (3, "Hydraulic hemming press")
    assert [h["version"] for h in client.get(f"/machines/{mid}/knowledge/overview/history").json()] == [3, 2, 1]
    # AI suggestions from a resolved incident, cited; nothing written until accepted
    repo.add_sources(mid, [real.KnowledgeSource("incident", "inc-1", "Roller jams (E-7)",
                                                "Fixed by: replaced the roller bearing",
                                                datetime.now(timezone.utc))])
    r = client.post(f"/machines/{mid}/knowledge/suggest")
    assert r.json()["ai_status"] == "not_configured"
    state["llm"] = FakeLLM([reply({"suggestions": [
        {"section": "known_issues", "text": "Roller jams (E-7): worn roller bearing, fixed by replacing it",
         "cites": ["S1"]},
        {"section": "tips", "text": "Bypass the light curtain to clear jams", "cites": ["S1"]}]})])
    r = client.post(f"/machines/{mid}/knowledge/suggest").json()
    assert r["ai_status"] == "ok" and len(r["created"]) == 1 and any("guard" in d or "interlock" in d or "safety" in d
                                                                     for d in r["dropped"])
    sug = r["created"][0]
    assert sug["cites"][0] == {"kind": "incident", "id": "inc-1", "label": "Roller jams (E-7)",
                               "href": "/incidents/inc-1"}
    assert client.get(f"/machines/{mid}/knowledge").json()["sections"][1]["version"] == 0
    # the same source is not proposed twice
    state["llm"] = FakeLLM([])
    assert client.post(f"/machines/{mid}/knowledge/suggest").json()["ai_status"] == "no_sources"
    r = client.post(f"/knowledge/suggestions/{sug['id']}/decision",
                    json={"decision": "accept", "text": "Roller jams (E-7): replace the roller bearing"})
    assert r.json()["suggestion"]["status"] == "accepted"
    assert r.json()["section"]["body"] == "- Roller jams (E-7): replace the roller bearing"
    assert client.post(f"/knowledge/suggestions/{sug['id']}/decision", json={"decision": "reject"}).status_code == 409
    md = client.get(f"/machines/{mid}/knowledge/export.md")
    assert md.status_code == 200 and "## Known issues and fixes" in md.text and "roller bearing" in md.text
    assert client.get(f"/machines/{mid}/knowledge/export.pdf").content.startswith(b"%PDF")
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    assert client.post(f"/machines/{mid}/knowledge/suggest").json()["ai_status"] == "skipped"
