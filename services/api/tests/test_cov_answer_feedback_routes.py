"""Coverage for api.routes.answer_feedback over an in-memory store.answer_feedback (tenant-keyed) and stubbed sources."""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
import store.answer_feedback as af
import store.fault_codes as fault_codes
from rules import answer_checks as ac

from api.routes import answer_feedback as routes
from cov267_api import install_session, make_client
from v3_harness import TENANT_B, USER_B, principal

NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 8)
MACHINE = uuid4()
LINE = uuid4()
RUNGS = [ac.ProgramRung(program="MainProgram", routine="Faults", number=1, text="XIC(Jam)OTL(Flt);")]


class FakeAF:
    def __init__(self):
        self.answers = {}
        self.fb = {}
        self.wrong = {}

    def marked_wrong(self, s, qk, ah):
        return self.wrong.get((s.tenant_id, qk, ah))

    def record_answer(self, s, a):
        rec = af.AnswerRecord(
            id=uuid4(), feature=a.feature, machine_id=a.machine_id, line_id=LINE if a.machine_id else None, question=a.question,
            answer_text=a.answer_text, citations=a.citations, checks=a.checks, checks_version=a.checks_version,
            citation_count=a.citation_count, verified_count=a.verified_count, all_verified=a.all_verified,
            changes_machine=a.changes_machine, question_key=a.question_key, answer_hash=a.answer_hash, period=a.period,
            request_id=a.request_id, created_by=None, created_at=NOW)
        self.answers.setdefault(s.tenant_id, []).append(rec)
        return rec

    def list_answers(self, s, *, machine_id=None, line_id=None, verdict=None, cursor=None, limit=50):
        items = [a for a in self.answers.get(s.tenant_id, []) if (machine_id is None or a.machine_id == machine_id)
                 and (line_id is None or a.line_id == line_id) and (verdict is None or a.verdict == verdict)]
        return store.Page(items=items[:limit], next_cursor=None)

    def get_answer(self, s, answer_id):
        for a in self.answers.get(s.tenant_id, []):
            if a.id == answer_id:
                return a
        raise store.StoreNotFound("answer not found")

    def give_feedback(self, s, answer_id, verdict, what_wrong=None):
        a = self.get_answer(s, answer_id)
        corr = N(id=uuid4()) if verdict == "wrong" and what_wrong else None
        fb = af.Feedback(id=uuid4(), answer_id=a.id, verdict=verdict, what_wrong=what_wrong,
                         suggestion_id=corr.id if corr else None, created_by=uuid4(), created_at=NOW, updated_at=NOW)
        return af.FeedbackResult(feedback=fb, answer=a, correction=corr)

    def accuracy_rollup(self, s, line_id, since):
        return [af.RollupRow(line_id=line_id, period=TODAY, answers=4, all_verified=3, rated=2, right=1, wrong=1, partly=0)]


@pytest.fixture
def env(monkeypatch):
    fake = FakeAF()
    for n in ("marked_wrong", "record_answer", "list_answers", "get_answer", "give_feedback", "accuracy_rollup"):
        monkeypatch.setattr(af, n, getattr(fake, n))
    install_session(monkeypatch)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_answers_today] = lambda: TODAY
    c.app.dependency_overrides[routes.get_source_loader] = lambda: (
        lambda s, machine_id, tenant, kinds: ac.Sources(rungs=RUNGS))
    return c, who, fake


BODY = {"feature": "troubleshoot", "machine_id": str(MACHINE), "question": "Why E21?",
        "answer_text": "Reset it then restart.", "citations": [{"citation": "MainProgram/Faults rung 1"},
                                                              {"citation": "MainProgram/Faults rung 9"}]}


def test_check_get_list_feedback_accuracy(env):
    c, _, fake = env
    r = c.post("/answers/check", json=BODY, headers={"x-request-id": "r" * 100})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["offered"] is True and b["citation_count"] == 2 and b["verified_count"] == 1 and b["all_verified"] is False
    assert fake.answers[next(iter(fake.answers))][0].request_id == "r" * 64
    aid = b["id"]
    assert c.get(f"/answers/{aid}").json()["id"] == aid
    assert len(c.get("/answers", params={"machine_id": str(MACHINE), "line_id": str(LINE)}).json()["items"]) == 1
    assert c.get("/answers", params={"verdict": "wrong"}).json()["items"] == []
    assert c.get("/answers", params={"limit": 0}).status_code == 422
    r = c.post(f"/answers/{aid}/feedback", json={"verdict": "wrong"})
    assert r.json()["correction_id"] is None and "Add what was wrong" in r.json()["correction_note"]
    r = c.post(f"/answers/{aid}/feedback", json={"verdict": "wrong", "what_wrong": "Wrong rung"})
    assert r.json()["correction_id"] and "Filed as a correction" in r.json()["correction_note"]
    r = c.post(f"/answers/{aid}/feedback", json={"verdict": "right"})
    assert r.json()["correction_note"] is None
    acc = c.get(f"/lines/{LINE}/accuracy", params={"weeks": 4}).json()
    assert acc["answers"] == 4 and acc["pilot_evidence"]["value"] == 75.0 and "3 of 4" in acc["pilot_evidence"]["text"]
    assert c.get(f"/lines/{LINE}/accuracy", params={"weeks": 0}).status_code == 422
    assert c.get(f"/lines/{LINE}/accuracy", params={"weeks": 53}).status_code == 422


def test_accuracy_with_no_answers(env, monkeypatch):
    c, _, _ = env
    monkeypatch.setattr(af, "accuracy_rollup", lambda s, line_id, since: [])
    b = c.get(f"/lines/{LINE}/accuracy").json()
    assert b["answers"] == 0 and b["pilot_evidence"]["value"] is None and b["pilot_evidence"]["text"] == "No cited answers yet."


def test_repeat_of_a_wrong_answer_is_not_offered(env):
    c, _, fake = env
    first = c.post("/answers/check", json=BODY).json()
    rec = fake.answers[next(iter(fake.answers))][0]
    fake.wrong[(next(iter(fake.answers)), rec.question_key, rec.answer_hash)] = af.WrongBefore(
        answer_id=uuid4(), feedback_id=uuid4(), what_wrong="Wrong rung", at=NOW)
    again = c.post("/answers/check", json=BODY).json()
    assert first["offered"] is True and again["offered"] is False and again["wrong_before"]["what_wrong"] == "Wrong rung"


def test_answers_are_per_tenant_and_404(env):
    c, who, _ = env
    aid = c.post("/answers/check", json=BODY).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/answers/{aid}").status_code == 404
    assert c.get("/answers").json()["items"] == []
    assert c.post(f"/answers/{aid}/feedback", json={"verdict": "right"}).status_code == 404
    assert c.get(f"/answers/{uuid4()}").status_code == 404


def test_scope_and_validation(env):
    c, who, _ = env
    assert c.post("/answers/check", json={**BODY, "citations": [{"page": -1}]}).status_code == 422
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.post("/answers/check", json=BODY).status_code == 403
    assert c.get("/answers").status_code == 403
    assert c.get(f"/lines/{LINE}/accuracy").status_code == 403
    assert c.post(f"/answers/{uuid4()}/feedback", json={"verdict": "right"}).status_code == 403


def test_defaults():
    assert routes.get_source_loader() is routes.load_sources
    assert isinstance(routes.get_answers_today(), date)


# ---- sources ---------------------------------------------------------------------------------------------------

def test_load_sources_for_every_kind(monkeypatch):
    monkeypatch.setattr(store, "machines", N(get=lambda s, m: N(id=m)))
    monkeypatch.setattr(routes, "_program_rungs", lambda s, m, t: RUNGS)
    monkeypatch.setattr(routes, "_manuals", lambda s, m, t: ([1], {"d": 2}, {"d": "Man"}))
    monkeypatch.setattr(routes, "_stock", lambda s, m: [ac.StockLine(catalog_number="A", qty_on_hand=1, bin_location=None)])
    monkeypatch.setattr(routes, "_orders", lambda s, m: ["WO1"])
    src = routes.load_sources(N(), MACHINE, "t", {"rung", "manual", "part", "work_order"})
    assert src.rungs == RUNGS and src.manual_page_counts == {"d": 2} and src.stock and src.work_orders == ["WO1"]


def test_load_sources_missing_machine_raises(monkeypatch):
    def nf(s, m):
        raise store.StoreNotFound("machine")

    monkeypatch.setattr(store, "machines", N(get=nf))
    with pytest.raises(store.StoreNotFound):
        routes.load_sources(N(), MACHINE, "t", {"rung"})


def test_safe_reraises_not_found():
    with pytest.raises(store.StoreNotFound):
        routes._safe(lambda: (_ for _ in ()).throw(store.StoreNotFound("x")), None, "w")


class Docs:
    def __init__(self, data):
        self.data = data

    def get(self, ref, tenant):
        v = self.data[ref]
        if isinstance(v, Exception):
            raise v
        return v


def test_program_rungs_walks_documents(monkeypatch):
    import jobqueue
    import parser as parser_pkg
    d1, d2, d3, d4, d5, d6 = (uuid4() for _ in range(6))
    devs = [N(source_document_id=x) for x in (d1, d2, d3, d4, d5, d6, d1, None)]
    monkeypatch.setattr(store, "devices", N(list_by_machine=lambda s, m, limit: N(items=devs)))
    kinds = {d1: ("pdf", "x"), d2: ("l5x", "T/big"), d3: ("l5x", "T/nologic"), d4: ("l5x", "T/bad"), d5: ("l5x", "T/ok"), d6: None}

    def doc_get(s, id_):
        v = kinds[id_]
        if v is None:
            raise store.StoreNotFound("doc")
        return N(kind=v[0], storage_ref=v[1])

    monkeypatch.setattr(store, "documents", N(get=doc_get))
    monkeypatch.setattr(jobqueue, "get_documents", lambda: Docs({
        "big": b"x" * (routes.MAX_PROGRAM_BYTES + 1), "nologic": b"a", "bad": b"b", "ok": b"c"}))

    def bli(raw):
        if raw == b"b":
            raise ValueError("not l5x")
        return N(has_logic=raw == b"c", rungs=RUNGS)

    monkeypatch.setattr(parser_pkg, "build_logic_index", bli)
    assert routes._program_rungs(N(), MACHINE, "T") == RUNGS
    monkeypatch.setattr(store, "devices", N(list_by_machine=lambda s, m, limit: N(items=[N(source_document_id=d3)])))
    assert routes._program_rungs(N(), MACHINE, "T") is None


def test_manuals_collects_pages_and_skips_unreadable(monkeypatch):
    import jobqueue
    import parser.documents as pd
    d1, d2 = uuid4(), uuid4()
    monkeypatch.setattr(fault_codes, "machine_manuals", lambda s, m, limit: [
        N(storage_ref="a", document_id=d1, filename="Man.pdf"), N(storage_ref="b", document_id=d2, filename=None)])
    monkeypatch.setattr(jobqueue, "get_documents", lambda: Docs({"a": b"pdf", "b": OSError("gone")}))
    monkeypatch.setattr(pd, "read_pdf", lambda raw: N(page_count=2, pages=[N(number=1, text="a"), N(number=2, text="b")]))
    pages, counts, titles = routes._manuals(N(), MACHINE, "t")
    assert len(pages) == 2 and counts == {str(d1): 2} and titles == {str(d1): "Man.pdf"}
    monkeypatch.setattr(jobqueue, "get_documents", lambda: Docs({"a": OSError("x"), "b": OSError("y")}))
    assert routes._manuals(N(), MACHINE, "t")[0] is None


def test_stock_and_orders(monkeypatch):
    item = N(raw_catalog_number=None, catalog_number="1756-L83E", qty_on_hand=None, bin_location="B1")
    monkeypatch.setattr(store, "risk_scores", N(plant_storeroom_ids=lambda s, m: [], machine_history=lambda s, m: [
        N(external_id="WO-1"), N(external_id=None), N()]))
    monkeypatch.setattr(store, "storeroom", N(list=lambda s, sid, limit: N(items=[N(item=item)])))
    assert routes._stock(N(), MACHINE) is None
    assert routes._orders(N(), MACHINE) == ["WO-1"]
    monkeypatch.setattr(store, "risk_scores", N(plant_storeroom_ids=lambda s, m: [uuid4()], machine_history=lambda s, m: []))
    out = routes._stock(N(), MACHINE)
    assert out[0].catalog_number == "1756-L83E" and out[0].qty_on_hand == 0
    assert routes._orders(N(), MACHINE) is None
