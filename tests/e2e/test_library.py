"""E2E (brief 106): a line owner keeps everything about the line in one place, and a machine's knowledge improves.

Line > Engineering: upload the press manual (rev A) -> a named approver releases it -> rev B with a change note is
released and supersedes A -> the whole line library exports as a zip with an index. The PFMEA is exported to XLSX
and imported back unchanged (AIAG-VDA AP recomputed by rules.fmea). A DOE study gets its design and run sheet,
results come in, rules.doe shows the effects and the recommended setting.
Machine > Knowledge: a person edits a section; the AI proposes a cited addition from a resolved incident (the
unsafe line never reaches a person); the person edits and accepts it; the page exports to Markdown.

Scripted model (no network), in-memory store stand-ins (services/api/tests); the real store is covered by
packages/store/tests/test_library_db.py.
"""
from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

SCOPES = frozenset({"plant:read", "plant:write", "ai:use", "review:write"})
FILTRATION = [45, 71, 48, 65, 68, 60, 80, 65, 43, 100, 45, 104, 75, 86, 70, 96]


class KnowledgeLLM:
    """Scripted, no network: cites the first source it is shown, and adds one line that bypasses a guard."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        prompt = messages[0].text
        self.prompts.append(prompt)
        ids = re.findall(r"^\[(S\d+)\]", prompt, re.M)
        body = {"suggestions": [
            {"section": "known_issues", "text": "Infeed jams: cam follower wear, fixed by replacing the follower",
             "cites": ids[:1]},
            {"section": "tips", "text": "Defeat the guard switch to clear jams faster", "cites": ids[:1]}]}
        return LLMResponse(text=json.dumps(body), model="fake-model-1", usage=Usage(600, 120))


@pytest.fixture
def env(monkeypatch):
    import store
    from jobqueue.documents import configure_documents
    from library_fake import FakeLibrary, FakePfmea, MemDocs
    from v3_harness import FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

    from api.routes import library

    db = install_fake_store(monkeypatch)
    repo = FakeLibrary(db)
    monkeypatch.setattr(store, "library", repo, raising=False)
    monkeypatch.setattr(store, "pm_plans", FakePfmea(), raising=False)
    configure_documents(MemDocs())
    c, who = make_client(library.router)          # until main.py registers it
    who.current = principal(scopes=SCOPES)
    llm = KnowledgeLLM()
    c.app.dependency_overrides[library.get_knowledge_llm] = lambda: llm
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Cartoning line 3")
    m = store.machines.create(s, line.id, "Cartoner")
    yield c, repo, llm, line, m
    configure_documents(None)


def test_line_engineering_library_fmea_doe_and_machine_knowledge(env):
    c, repo, llm, line, m = env
    from store.library import KnowledgeSource

    # 1. Upload rev A, a named approver releases it
    r = c.post(f"/lines/{line.id}/library", files={"file": ("cartoner-manual.pdf", b"%PDF-1.4 A", "application/pdf")},
               data={"title": "Cartoner maintenance manual", "kind": "maintenance", "machine_id": str(m.id),
                     "tags": "manual"})
    assert r.status_code == 201, r.text
    item = r.json()
    rel = c.post(f"/library/revisions/{item['revisions'][0]['id']}/release", json={"approver_name": "Dana Lee"})
    assert rel.json()["current_label"] == "A"

    # 2. Rev B with a change note supersedes A once released
    r = c.post(f"/library/items/{item['id']}/revisions",
               files={"file": ("cartoner-manual.pdf", b"%PDF-1.4 B", "application/pdf")},
               data={"change_note": "New infeed cam section"})
    rev_b = r.json()["revisions"][-1]
    r = c.post(f"/library/revisions/{rev_b['id']}/release", json={"approver_name": "Sam Ortiz"})
    assert [(x["label"], x["status"]) for x in r.json()["revisions"]] == [("A", "superseded"), ("B", "released")]
    assert c.get(f"/library/revisions/{item['revisions'][0]['id']}/file").content == b"%PDF-1.4 A"

    # 3. Export the line library as a zip with an index
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/lines/{line.id}/library/export.zip").content))
    index = z.read("index.csv").decode()
    assert "superseded" in index and "Sam Ortiz" in index and "New infeed cam section" in index
    assert [z.read(n) for n in z.namelist() if n != "index.csv"] == [b"%PDF-1.4 B"]

    # 4. PFMEA: edit, export to XLSX, import back unchanged
    row = {"item": "OP10 carton erect", "failure_mode": "Carton not squared", "effect": "Jam at infeed",
           "severity": 5, "cause": "Cam wear", "occurrence": 6, "detection": 7, "detection_control": "Operator"}
    f = c.post(f"/lines/{line.id}/fmeas", json={"type": "pfmea", "title": "Cartoning PFMEA",
                                                "machine_id": str(m.id), "rows": [{"row": row}]}).json()
    assert f["rows"][0]["score"]["action_priority"] == "M"
    x = c.get(f"/fmeas/{f['id']}/export.xlsx").content
    back = c.post(f"/lines/{line.id}/fmeas/import", data={"type": "pfmea"},
                  files={"file": ("cartoning.xlsx", x, "application/octet-stream")}).json()
    assert [r_["row"] for r_ in back["fmea"]["rows"]] == [r_["row"] for r_ in f["rows"]]
    assert back["fmea"]["rows"][0]["score"] == f["rows"][0]["score"]

    # 5. DOE: design -> run sheet -> results -> effects and the recommended setting
    d = c.post(f"/lines/{line.id}/does", json={
        "title": "Glue line quality", "machine_id": str(m.id), "seed": 7,
        "factors": [{"name": "Glue temp", "low": 150, "high": 170, "unit": "C"}, {"name": "Speed", "low": 80, "high": 100},
                    {"name": "Pressure", "low": 2, "high": 3, "unit": "bar"}, {"name": "Dwell", "low": 1, "high": 2}],
        "responses": [{"name": "Bond strength", "goal": "maximize"}]}).json()
    assert d["design"]["runs_count"] == 16
    assert c.get(f"/does/{d['id']}/runsheet.xlsx").status_code == 200
    res = {"Bond strength": {str(i + 1): [v] for i, v in enumerate(FILTRATION)}}
    a = c.put(f"/does/{d['id']}/results", json={"results": res}).json()["analysis"]["Bond strength"]
    eff = {e["term"]: e["effect"] for e in a["effects"]}
    assert eff["A"] == pytest.approx(21.625) and eff["A:C"] == pytest.approx(-18.125)
    assert a["recommended"]["actual"] == {"Glue temp": 170, "Speed": 80, "Pressure": 2, "Dwell": 2}
    assert c.get(f"/does/{d['id']}/summary.pdf").content.startswith(b"%PDF")

    # 6. Machine knowledge: edit, AI suggestion (cited, unsafe line dropped), edit + accept, export
    r = c.put(f"/machines/{m.id}/knowledge/overview", json={"body": "Wraparound cartoner, 120 cartons/min",
                                                            "base_version": 0})
    assert r.json()["version"] == 1
    repo.add_sources(m.id, [KnowledgeSource("incident", "inc-42", "Infeed jams (E-12)",
                                            "Fixed by: replaced the cam follower", datetime.now(timezone.utc))])
    s = c.post(f"/machines/{m.id}/knowledge/suggest").json()
    assert s["ai_status"] == "ok" and len(s["created"]) == 1 and len(s["dropped"]) == 1
    assert "[S1] incident: Infeed jams (E-12)" in llm.prompts[0]
    sug = s["created"][0]
    assert sug["cites"][0]["href"] == "/incidents/inc-42"
    page = c.get(f"/machines/{m.id}/knowledge").json()
    assert page["suggestions"][0]["id"] == sug["id"] and page["sections"][1]["body"] == ""    # nothing auto-edited
    assert [x["title"] for x in page["documents"]] == ["Cartoner maintenance manual"]
    r = c.post(f"/knowledge/suggestions/{sug['id']}/decision",
               json={"decision": "accept", "text": "Infeed jams (E-12): cam follower wear; replace the follower"})
    assert r.json()["section"]["body"] == "- Infeed jams (E-12): cam follower wear; replace the follower"
    md = c.get(f"/machines/{m.id}/knowledge/export.md").text
    assert "Wraparound cartoner" in md and "replace the follower" in md and "Cartoner maintenance manual" in md
