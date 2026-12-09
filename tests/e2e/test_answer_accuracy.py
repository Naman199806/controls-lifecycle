"""E2E (brief 120): a cited troubleshoot answer is checked before it is shown, a tech marks it wrong, the line's
accuracy updates, the correction waits for review on the machine's knowledge page, and the same answer is not
offered again unchanged.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). The machine's files are synthetic and
go through the real readers: the PLC program through ``parser.build_logic_index``, the manual through
``parser.documents.read_pdf`` (reportlab PDF), the storeroom through ``parser.import_storeroom_csv``. The checks are
``rules.answer_checks``; the answer is the shape ``POST /machines/{id}/troubleshoot`` returns. No LLM, no network.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
PROGRAM = ROOT / "packages" / "parser" / "tests" / "fixtures" / "trace_capper_faults.L5X"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "packages" / "parser" / "tests" / "documents"))
SCOPES = frozenset({"plant:read", "plant:write"})
STOREROOM_CSV = b"Part Number,Description,Qty On Hand,Bin\n2090-CPWM7DF-16AA10,Motor power cable,2,A-14\n" \
                b"R-BR-750,Braking resistor,0,B-02\n"


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.answer_record')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0052 existed
                files = [MIGRATIONS / "0052_answer_feedback.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def machine_files(manual_id: str):
    """The machine's files, read by the real parsers into what the checks compare against."""
    from fault_pdfs import sp200_fault_manual
    from parser import build_logic_index, import_storeroom_csv
    from parser.documents import read_pdf
    from rules import answer_checks as ac

    pdf = read_pdf(sp200_fault_manual())
    stock = import_storeroom_csv(STOREROOM_CSV).items
    return ac.Sources(
        rungs=list(build_logic_index(PROGRAM).rungs),
        manual_pages=[ac.ManualPageText(document_id=manual_id, page=p.number, text=p.text) for p in pdf.pages],
        manual_page_counts={manual_id: pdf.page_count}, manual_titles={manual_id: "SP-200 manual.pdf"},
        stock=[ac.StockLine(catalog_number=i.raw_catalog_number, qty_on_hand=i.qty_on_hand, bin_location=i.bin_location)
               for i in stock])


def troubleshoot_answer(manual_id: str, *, step: str) -> dict:
    """What POST /machines/{id}/troubleshoot returns (trimmed), plus the fault trace's rung citations."""
    return {
        "causes": [{"text": "Shorted motor cable", "sources": ["fault:1"]}],
        "fix_steps": [{"text": step, "sources": [f"manual:{manual_id}:p3", "part:2090-CPWM7DF-16AA10"]}],
        "citations": [
            {"id": "fault:1", "kind": "fault_code", "label": "Fault table E-101, SP-200 manual.pdf p.2",
             "document_id": manual_id, "page": 2, "quote": "E-101 Servo overcurrent Shorted motor cable"},
            # the bad one: page 3 does not say this
            {"id": f"manual:{manual_id}:p3", "kind": "manual", "label": "SP-200 manual.pdf p.3", "document_id": manual_id,
             "page": 3, "quote": "Replace the motor cable after every E-101"},
            {"id": "part:2090-CPWM7DF-16AA10", "kind": "part", "label": "Part 2090-CPWM7DF-16AA10"},
            {"citation": "MainProgram/Faults rung 1"},
        ],
    }


def as_check_body(machine_id: str, question: str, ans: dict) -> dict:
    """How CitedAnswer posts an answer before showing it."""
    text_ = " ".join([x["text"] for x in ans["causes"]] + [x["text"] for x in ans["fix_steps"]])
    return {"feature": "troubleshoot", "machine_id": machine_id, "question": question, "answer_text": text_,
            "citations": ans["citations"]}


def test_bad_citation_marked_wrong_accuracy_and_correction(engine, monkeypatch):
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import answer_feedback, library

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    tech = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": tech})
        tid = conn.execute(text("insert into tenant (name) values ('Answers e2e') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": tech})
    with tenant_session(engine, tid, tech) as s:
        p = plants.create(s, "Plant North")
        ln = lines.create(s, p.id, "Press line 1")
        m = machines.create(s, ln.id, "SP-200 servo press")
    line_id, machine_id = str(ln.id), str(m.id)
    manual_id = str(uuid.uuid4())

    c, who = make_client(answer_feedback.router, library.router)   # until api.main registers it (integration notes)
    who.current = principal(tenant=str(tid), user=str(tech), scopes=SCOPES)
    c.app.dependency_overrides[answer_feedback.get_answers_today] = lambda: date(2026, 12, 8)
    files = machine_files(manual_id)
    c.app.dependency_overrides[answer_feedback.get_source_loader] = lambda: (lambda s, mid, t, kinds: files)

    # 1. The troubleshoot answer is checked before it is shown: one citation could not be verified.
    q = "E-101 on the press, what do I do?"
    ans = troubleshoot_answer(manual_id, step="Replace motor cable 2090-CPWM7DF-16AA10.")
    r = c.post("/answers/check", json=as_check_body(machine_id, q, ans))
    assert r.status_code == 200, r.text
    shown = r.json()
    by_id = {x["citation_id"]: x for x in shown["results"]}
    assert by_id["fault:1"]["status"] == "verified"
    assert by_id[f"manual:{manual_id}:p3"]["message"] == (
        "Could not verify: page 3 of SP-200 manual.pdf does not contain the quoted text.")
    assert by_id["part:2090-CPWM7DF-16AA10"]["message"] == (
        "2090-CPWM7DF-16AA10 is in the storeroom list: 2 on hand (bin A-14).")
    assert by_id["MainProgram/Faults rung 1"]["status"] == "verified"
    assert by_id["MainProgram/Faults rung 1"]["open"]["number"] == 1
    assert shown["summary"] == "Could not verify: 1 of 4 cited sources did not check out."
    assert shown["offered"] and shown["verify_before_acting"]          # "Replace ..." changes the machine

    acc = c.get(f"/lines/{line_id}/accuracy").json()
    assert (acc["answers"], acc["all_verified"], acc["rated"]) == (1, 0, 0)

    # 2. The tech marks it wrong and says why.
    fb = c.post(f"/answers/{shown['id']}/feedback",
                json={"verdict": "wrong", "what_wrong": "Page 3 is the alarm table; the cable was fine, X3 was loose."})
    assert fb.status_code == 200, fb.text
    assert fb.json()["correction_id"]

    # 3. Accuracy updates for the line (and the pilot evidence value with it).
    acc = c.get(f"/lines/{line_id}/accuracy").json()
    assert (acc["answers"], acc["rated"], acc["wrong"], acc["share_right"]) == (1, 1, 1, 0)
    assert acc["pilot_evidence"] == {**acc["pilot_evidence"], "criterion": "cited_answers_verified", "value": 0}

    # 4. The correction waits for review on the machine's knowledge page; nothing is written there yet.
    k = c.get(f"/machines/{machine_id}/knowledge")
    assert k.status_code == 200, k.text
    sugs = k.json()["suggestions"]
    assert [x["id"] for x in sugs] == [fb.json()["correction_id"]]
    assert sugs[0]["status"] == "proposed" and sugs[0]["section"] == "known_issues" and "X3 was loose" in sugs[0]["text"]
    assert all(not sec.get("body") for sec in k.json()["sections"])

    # 5. The same answer is not offered again unchanged; a changed answer is, and a right verdict counts.
    again = c.post("/answers/check", json=as_check_body(machine_id, q, ans)).json()
    assert not again["offered"] and "X3 was loose" in again["wrong_before"]["what_wrong"]
    fixed = troubleshoot_answer(manual_id, step="Reseat connector X3, then check motor cable insulation.")
    fixed["citations"][1]["quote"] = "Replace resistor R-BR-750"           # now on page 3
    better = c.post("/answers/check", json=as_check_body(machine_id, q, fixed)).json()
    assert better["offered"] and better["all_verified"] and better["summary"] == (
        "All 4 cited sources checked against your files.")
    assert c.post(f"/answers/{better['id']}/feedback", json={"verdict": "right"}).status_code == 200
    acc = c.get(f"/lines/{line_id}/accuracy").json()
    assert (acc["answers"], acc["all_verified"], acc["rated"], acc["right"], acc["wrong"]) == (3, 1, 2, 1, 1)
    assert acc["share_right"] == 0.5 and acc["pilot_evidence"]["value"] == pytest.approx(33.3)
