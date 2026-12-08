"""Answer accuracy routes (brief 120). The flow runs on a real Postgres (all migrations, RLS) and skips without
STORE_TEST_DATABASE_URL; the source loader and validation are tested without a database. No network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import os
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from rules import answer_checks as ac
from sqlalchemy import text

from api.routes import answer_feedback as routes

REPO = Path(__file__).resolve().parents[3]
TODAY = date(2026, 12, 8)
SCOPES = frozenset({"plant:read"})
RUNGS = [ac.ProgramRung(program="MainProgram", routine="Faults", number=n, text=t) for n, t in
         enumerate(["XIC(Jam_PE)TON(Jam_Tmr,2000,0);", "XIC(Jam_Tmr.DN)OTL(Flt_Capper_Jam);",
                    "XIC(Reset_PB)OTU(Flt_Capper_Jam);"])]
DOC = "11111111-2222-3333-4444-555555555555"
SOURCES = ac.Sources(rungs=RUNGS, manual_pages=[ac.ManualPageText(document_id=DOC, page=12,
                                                                  text="E21 Capper jam. Clear the starwheel.")],
                     manual_page_counts={DOC: 40}, manual_titles={DOC: "SC-400 manual"},
                     stock=[ac.StockLine(catalog_number="42EF-P2MPB-F4", qty_on_hand=2, bin_location="C-01")])
BODY = {"feature": "troubleshoot", "question": "Why is E21 on?",
        "answer_text": "Rung 1 latches the jam fault. Clear the starwheel, then reset.",
        "citations": [{"citation": "MainProgram/Faults rung 1"},
                      {"citation": "MainProgram/Faults rung 42"},
                      {"id": f"manual:{DOC}:p12", "kind": "manual", "label": "SC-400 manual p.12",
                       "document_id": DOC, "page": 12, "quote": "Clear the starwheel"},
                      {"id": "part:42EF-P2MPB-F4", "kind": "part", "label": "Part 42EF-P2MPB-F4"}]}


# ---- without a database -----------------------------------------------------------------------------

def test_load_sources_without_a_machine_has_nothing_on_file():
    src = routes.load_sources(object(), None, "t", {"rung", "manual"})
    assert src.rungs is None and src.manual_pages is None and src.stock is None


def test_load_sources_reads_only_what_is_cited_and_degrades(monkeypatch):
    import store
    calls = []
    monkeypatch.setattr(store.machines, "get", lambda s, mid: SimpleNamespace(id=mid))
    monkeypatch.setattr(routes, "_program_rungs", lambda s, m, t: calls.append("program") or RUNGS)
    monkeypatch.setattr(routes, "_stock", lambda s, m: (_ for _ in ()).throw(RuntimeError("storeroom down")))
    monkeypatch.setattr(routes, "_manuals", lambda s, m, t: calls.append("manuals") or (None, {}, {}))
    src = routes.load_sources(object(), uuid.uuid4(), "t", {"rung", "part"})
    assert calls == ["program"] and src.rungs == RUNGS and src.stock is None    # failing section -> not on file


def test_answer_out_adds_verify_before_acting_only_when_the_machine_changes():
    rec = SimpleNamespace(id=uuid.uuid4(), feature="voice", machine_id=None, line_id=None, question="q",
                          answer_text="a", checks={"results": [], "summary": "s"}, citation_count=0,
                          verified_count=0, all_verified=False, checks_version="v", changes_machine=True,
                          verdict=None, my_verdict=None, created_at="2026-12-08T00:00:00Z")
    assert routes.answer_out(rec).verify_before_acting == ac.VERIFY_BEFORE_ACTING
    rec.changes_machine = False
    assert routes.answer_out(rec).verify_before_acting is None


def test_check_validates_the_body():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    assert c.post("/answers/check", json={**BODY, "feature": "nope"}).status_code == 422
    assert c.post("/answers/check", json={**BODY, "question": ""}).status_code == 422
    assert c.post("/answers/x/feedback", json={"verdict": "right"}).status_code == 422
    assert c.post(f"/answers/{uuid.uuid4()}/feedback", json={"verdict": "maybe"}).status_code == 422


# ---- on a real database ------------------------------------------------------------------------------

def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.answer_record')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0052 existed
                files = [REPO / "db" / "migrations" / "0052_answer_feedback.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Answers Tenant A", "Answers Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_answers_today] = lambda: TODAY
    c.app.dependency_overrides[routes.get_source_loader] = lambda: (lambda s, m, t, k: SOURCES)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=SCOPES)
    return c, who, principal


def a_machine(engine, tenant):
    from store import lines, machines, plants, tenant_session
    with tenant_session(engine, tenant[0], tenant[1]) as s:
        p = plants.create(s, f"Answers plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Capper line")
        m = machines.create(s, ln.id, "Capper 1")
    return str(ln.id), str(m.id)


def test_check_mark_wrong_correction_accuracy_and_no_repeat(engine, client, tenants):
    c, who, principal = client
    line_id, machine_id = a_machine(engine, tenants[0])
    r = c.post("/answers/check", json={**BODY, "machine_id": machine_id})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["offered"] and a["wrong_before"] is None and a["line_id"] == line_id
    assert [x["status"] for x in a["results"]] == ["verified", "not_verified", "verified", "verified"]
    assert a["results"][1]["message"] == "Could not verify: MainProgram/Faults has no rung 42 (last is rung 2)."
    assert a["results"][0]["open"] == {**a["results"][0]["open"], "kind": "rung", "program": "MainProgram",
                                       "routine": "Faults", "number": 1}
    assert a["results"][3]["qty_on_hand"] == 2 and a["results"][3]["open"]["bins"] == ["C-01"]
    assert (a["citation_count"], a["verified_count"], a["all_verified"]) == (4, 3, False)
    assert a["summary"] == "Could not verify: 1 of 4 cited sources did not check out."
    assert a["changes_machine"] and a["verify_before_acting"].startswith("Verify before acting")

    acc = c.get(f"/lines/{line_id}/accuracy").json()
    assert (acc["answers"], acc["rated"], acc["all_verified"], acc["share_right"]) == (1, 0, 0, None)
    assert acc["pilot_evidence"]["criterion"] == "cited_answers_verified" and acc["pilot_evidence"]["value"] == 0

    f = c.post(f"/answers/{a['id']}/feedback", json={"verdict": "wrong", "what_wrong": "The jam is latched on rung 3"})
    assert f.status_code == 200, f.text
    fb = f.json()
    assert fb["verdict"] == "wrong" and fb["correction_id"] and fb["answer"]["my_verdict"] == "wrong"
    assert fb["correction_note"] == "Filed as a correction for review on the machine's knowledge page."

    from store import library, tenant_session
    with tenant_session(engine, *tenants[0]) as s:
        sug = library.list_suggestions(s, uuid.UUID(machine_id))
    assert [x.id for x in sug] == [uuid.UUID(fb["correction_id"])] and "rung 3" in sug[0].text

    acc = c.get(f"/lines/{line_id}/accuracy").json()
    assert (acc["answers"], acc["rated"], acc["wrong"], acc["share_right"]) == (1, 1, 1, 0)

    # the same answer to the same question is not offered again unchanged
    again = c.post("/answers/check", json={**BODY, "machine_id": machine_id, "question": "why is e21  ON"}).json()
    assert not again["offered"] and again["wrong_before"]["what_wrong"] == "The jam is latched on rung 3"
    changed = c.post("/answers/check", json={**BODY, "machine_id": machine_id,
                                             "answer_text": "Rung 3 latches the jam fault."}).json()
    assert changed["offered"]
    ok = c.post(f"/answers/{changed['id']}/feedback", json={"verdict": "right"}).json()
    assert ok["correction_id"] is None and ok["correction_note"] is None
    acc = c.get(f"/lines/{line_id}/accuracy").json()
    assert (acc["answers"], acc["rated"], acc["right"], acc["wrong"], acc["share_right"]) == (3, 2, 1, 1, 0.5)
    assert [w["period"] for w in acc["trend"]] == ["2026-12-07"]
    assert acc["headline"].startswith("50% of rated answers marked right (1 of 2)")

    lst = c.get("/answers", params={"line_id": line_id, "verdict": "wrong"}).json()
    assert [x["id"] for x in lst["items"]] == [a["id"]]
    assert c.get(f"/answers/{a['id']}").json()["verdict"] == "wrong"
    w = c.post(f"/answers/{a['id']}/feedback", json={"verdict": "wrong"}).json()
    assert w["correction_note"] == "Add what was wrong to file a correction for review."


def test_another_tenant_sees_nothing(engine, client, tenants):
    c, who, principal = client
    line_id, machine_id = a_machine(engine, tenants[0])
    a = c.post("/answers/check", json={**BODY, "machine_id": machine_id}).json()
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=SCOPES)
    assert c.get(f"/answers/{a['id']}").status_code == 404
    assert c.post(f"/answers/{a['id']}/feedback", json={"verdict": "right"}).status_code == 404
    assert c.get(f"/lines/{line_id}/accuracy").status_code == 404
    assert c.get("/answers").json()["items"] == []


def test_check_with_the_real_loader_and_nothing_on_file(engine, client, tenants):
    c, who, principal = client
    c.app.dependency_overrides.pop(routes.get_source_loader)
    _, machine_id = a_machine(engine, tenants[0])
    a = c.post("/answers/check", json={**BODY, "machine_id": machine_id}).json()
    assert [x["message"] for x in a["results"]] == [
        "Could not verify: no PLC program is on file for this machine.",
        "Could not verify: no PLC program is on file for this machine.",
        "Could not verify: that manual is not on file for this machine.",
        "Could not verify: no storeroom list is on file for this plant."]
    assert c.post("/answers/check", json={**BODY, "machine_id": str(uuid.uuid4())}).status_code == 404
