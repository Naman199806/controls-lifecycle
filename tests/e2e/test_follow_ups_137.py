"""E2E (brief 137): follow-ups from briefs 117, 123 and 131.

1. Slack through the queue: a tech writes "@Racklore F214 on robot 4" (recorded, signed Events API payload); the API
   acknowledges and queues a ``chat_answer`` job; the worker answers with the real troubleshoot assistant (FakeLLM)
   and posts ONE threaded reply that cites the fault table and drops the unsafe "compatible" line. Slack's retry of
   the same event maps to the same job: no second reply.
2. Cockpit morning digest: Filler line 1 has an open incident and a PM due; at 06:05 (the Early shift started at 06:00)
   the worker sends the line owner the cockpit card by email, ranked by ``rules.today`` with each item's reason and a
   link back to the cockpit; the maintenance tech on the line gets nothing; a later tick sends nothing twice.
3. Troubleshooting in the tech's language: the same question with ``user_locale = es`` comes back in Spanish with the
   same citations, part numbers and fault code; safety text keeps the source language beside the translation.

In-memory stand-ins and FakeLLM: no database, no network. Read-only toward PLCs, MES and the CMMS throughout.
"""
from __future__ import annotations

import json
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "worker" / "tests"))
FIX = ROOT / "services" / "api" / "tests" / "fixtures" / "chat"
SECRET = "e2e-synthetic-signing-secret"


def _signed(body: bytes) -> dict[str, str]:
    from api.routes import chat

    ts = str(int(time.time()))
    return {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": chat.slack_signature(SECRET, ts, body),
            "Content-Type": "application/json"}


def _script():
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, ToolCall

    return FakeLLM([
        LLMResponse(tool_calls=[ToolCall("c0", "lookup_fault_code", {"code": "F214"})], model="fake-1"),
        LLMResponse(text=json.dumps({"causes": [], "checks": [], "parts": [], "not_covered": None,
                                     "fix_steps": [{"text": "Reseat the J2 encoder connector", "sources": ["fault:f214"]},
                                                   {"text": "Any pulse coder is compatible, fit one",
                                                    "sources": ["fault:f214"]}]}), model="fake-1"),
    ])


def test_slack_question_answered_by_the_worker_through_the_queue(monkeypatch):
    import jobqueue.client
    from ai.features.chat_answer import MachineOption
    from ai.features.troubleshoot import answer_dict, troubleshoot
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from jobqueue import set_dispatcher
    from jobqueue.status import MemoryJobStore, get_store, set_store

    from api.routes import chat
    from api.routes.troubleshoot import build_context
    from worker import jobs_chat

    for k, v in {"SLACK_SIGNING_SECRET": SECRET, "CHAT_ANSWER_QUEUE": "1", "CHAT_ASKS_PER_MIN": "100",
                 "CHAT_WEB_BASE_URL": "https://app.racklore.test"}.items():
        monkeypatch.setenv(k, v)
    chat.get_chat_settings.cache_clear()
    chat._bucket.cache_clear()
    monkeypatch.setattr(jobqueue.client, "KINDS", (*jobqueue.client.KINDS, "chat_answer"))

    r4 = uuid.uuid4()
    machine = SimpleNamespace(id=r4, name="Robot 4", oem="FANUC", model="R-2000iC", category="robot")
    fault = SimpleNamespace(id="f214", code="F214", meaning="Pulse coder disconnected", causes=("J2 cable loose",),
                            remedy="Reseat the J2 encoder connector", source_document_id=None, page=12,
                            quote="F214 Pulse coder disconnected", document_filename="R-2000iC manual.pdf")
    ctx = build_context(machine, faults=[fault])
    llm = _script()
    grant = SimpleNamespace(install_id=1, tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), secret_ref=None,
                            channel_lines={"C0LINE0004": {"line_id": str(uuid.uuid4())}})

    class Backend:                                   # one install, shared by the API edge and the worker
        def __init__(self):
            self.seen, self.logs = set(), []

        def find_install(self, platform, workspace_id):
            return grant if workspace_id == "T0RACKLORE1" else None

        def begin(self, grant, *, event_id, **kw):
            if event_id in self.seen:
                return None, []
            self.seen.add(event_id)
            return uuid.uuid4(), [MachineOption(str(r4), "Robot 4"), MachineOption(str(uuid.uuid4()), "Robot 5")]

        def answer(self, grant, machine_id, *, question, fault_code):
            return answer_dict(troubleshoot(llm, ctx, question=question, fault_code=fault_code))

        def finish(self, grant, log_id, **kw):
            self.logs.append(kw)

    class Replier:
        def __init__(self):
            self.replies = []

        def user_name(self, job, grant):
            return "Sam Ortiz"

        def send(self, job, grant, text):
            self.replies.append((job.reply, text))
            return f"1765180801.{len(self.replies):06d}"

    backend, replier = Backend(), Replier()
    monkeypatch.setattr(jobs_chat, "default_backend", lambda: backend)
    monkeypatch.setattr(jobs_chat, "default_replier", lambda: replier)
    monkeypatch.setattr(jobs_chat, "default_llm", lambda: None)

    queued = []
    set_store(MemoryJobStore())
    set_dispatcher(lambda kind, kw: queued.append((kind, kw)))     # the broker; the worker drains it below
    try:
        app = FastAPI()
        app.include_router(chat.router)
        app.dependency_overrides[chat.get_chat_backend] = lambda: backend
        app.dependency_overrides[chat.get_chat_llm] = lambda: None
        c = TestClient(app)
        body = (FIX / "slack_app_mention.json").read_bytes()
        assert c.post("/chat/slack/events", content=body, headers=_signed(body)).json() == {"ok": True}
        c.post("/chat/slack/events", content=body, headers={**_signed(body), "X-Slack-Retry-Num": "1"})
        assert replier.replies == [] and len(queued) == 1                  # acked; nothing answered in the API
        ((kind, kw),) = queued
        assert kind == "chat_answer" and "xoxb" not in json.dumps(kw)
        jobs_chat.chat_answer.apply(kwargs=kw)                             # the worker runs the job
        assert get_store().get(kw["job_id"]).result == {"status": "answered", "platform": "slack"}
        jobs_chat.chat_answer.apply(kwargs=kw)                             # a redelivery is a no-op
        assert get_store().get(kw["job_id"]).result == {"status": "ignored", "platform": "slack"}
    finally:
        set_dispatcher(None)
        set_store(None)
        chat.get_chat_settings.cache_clear()

    assert len(replier.replies) == 1
    reply, md = replier.replies[0]
    assert reply["thread_ts"] == "1765180800.000100"
    assert "Reseat the J2 encoder connector [1]" in md
    assert "[1] Fault table F214, R-2000iC manual.pdf p.12" in md
    assert "compatible" not in md.lower()
    assert f"https://app.racklore.test/machines/{r4}?fault=F214" in md
    assert backend.logs[0]["status"] == "answered"


def test_cockpit_digest_reaches_the_line_owner_at_shift_start():
    from rules import today as td
    from schedules_fakes import LINE1, OWNER, TECH, TENANT, Cal, FakeFacts, MemoryRepo, at, recipient, team

    from worker import jobs_cockpit_digest as cd
    from worker.schedules import MemorySinks, Tick

    shifts = [{"name": "Early", "start": "06:00", "end": "14:00"}, {"name": "Late", "start": "14:00", "end": "22:00"}]

    class Source:                                    # the cockpit's inputs for Filler line 1 this morning
        def calendars(self):
            return [Cal(LINE1, "Filler line 1", "UTC", shifts, None)]

        def card(self, line_id, now, app_url):
            cands = [td.Candidate(kind="pm_due", ref="pm1", title="Lube the capper", href="/machines/m1/pm",
                                  machine="Capper", due_on=now.date()),
                     td.Candidate(kind="incident", ref="i1", title="Filler stops on E-101", href="/incidents/i1",
                                  machine="Filler", severity="high", since_days=1)]
            ranked = td.rank_today(cands, as_of=now.date())
            link = f"{app_url}/lines/{line_id}"
            d = td.digest(line="Filler line 1", as_of=now.date(), oee=0.68, target=None, items=ranked,
                          losses=[{"label": "Bottle jam", "minutes": 40.0, "dollars": td.loss_dollars(40, 25_000)}],
                          link=link)
            return cd.CockpitCard(line_id=line_id, line_name="Filler line 1", subject=d.subject, text=d.text, link=link)

    clock = {"now": at(6, 5)}
    repo = MemoryRepo([recipient(OWNER, "engineer", owned=[LINE1]), recipient(TECH, "maintenance", member=[LINE1])],
                      team(), clock=lambda: clock["now"])
    sinks = MemorySinks()

    def tick(when):
        clock["now"] = when
        return cd.run_digests(Tick(tenant_id=TENANT, now=when, repo=repo, facts=FakeFacts(), sink_factory=sinks,
                                   app_url="https://app.racklore.test"), Source())

    assert tick(at(5, 55)) == {}
    tick(at(6, 5))
    tick(at(6, 30))
    (mail,) = sinks.by_channel["email"].sent
    assert mail.to == "aaaa@example.com"
    assert mail.subject.startswith("Filler line 1: OEE 68.0%") and "2 things to do today" in mail.subject
    lines = mail.text.splitlines()
    first = next(i for i, x in enumerate(lines) if x.startswith("1. "))
    assert lines[first].startswith("1. Filler stops on E-101") and "Lube the capper" in lines[first + 1]
    assert "Bottle jam: 40 min" in mail.text and f"https://app.racklore.test/lines/{LINE1}" in mail.text
    assert not [r for r in repo.rows if r.user_id == TECH]
    tick(at(6, 5) + timedelta(days=1))
    assert len(sinks.by_channel["email"].sent) == 2                       # the next morning, a new card


def test_troubleshoot_answers_in_the_users_language_with_the_same_citations(monkeypatch):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, ToolCall
    from ai.features.troubleshoot import evals
    from api.routes import troubleshoot
    from troubleshoot_fake import install_fake_troubleshoot
    from v3_harness import ALL_SCOPES, TENANT_A, USER_A, FakeSession, install_fake_store, make_client, principal

    import store

    db = install_fake_store(monkeypatch)
    install_fake_troubleshoot(monkeypatch, machine_get=lambda s, mid: store.machines.get(s, mid))
    client, who = make_client(troubleshoot.router)
    who.current = principal(scopes=ALL_SCOPES | {"ai:use"})
    m = db.insert(FakeSession(TENANT_A, USER_A), "machine", line_id=uuid.uuid4(), name="SP-200 servo press",
                  criticality=3, downtime_cost_per_hour=None, category="press", oem="Acme Press Co", model="SP-200")

    def ask(body, reply):
        base = {"causes": [], "checks": [], "fix_steps": [], "parts": [], "not_covered": None, **reply}
        llm = FakeLLM([LLMResponse(tool_calls=[ToolCall("c1", "lookup_fault_code", {"code": "E-102"})], model="f"),
                       LLMResponse(text=json.dumps(base), model="f")])
        client.app.dependency_overrides[troubleshoot.get_troubleshoot_llm] = lambda: llm
        client.app.dependency_overrides[troubleshoot.get_context_loader] = lambda: (lambda p, mid: evals.sp200())
        r = client.post(f"/machines/{m.id}/troubleshoot", json={"fault_code": "E-102", **body})
        assert r.status_code == 200, r.text
        return r.json()

    en = ask({}, {"fix_steps": [{"text": "Reseat plug X5; replace 2090-CFBM7DF-CEAA10.", "sources": ["fault:f102"]}]})
    es = ask({"user_locale": "es-MX"},
             {"fix_steps": [{"text": "Reasiente el conector X5; cambie 2090-CFBM7DF-CEAA10.", "sources": ["fault:f102"]}],
              "gists": {"fault:f102": "E-102: encoder perdido."}})
    client.app.dependency_overrides.clear()
    assert (en["language"], es["language"]) == ("en", "es")
    assert es["fix_steps"][0]["text"].startswith("Reasiente") and "2090-CFBM7DF-CEAA10" in es["fix_steps"][0]["text"]
    assert [c["id"] for c in es["citations"]] == [c["id"] for c in en["citations"]] and es["fault_code"] == "E-102"
    assert all(x["text"] == y["text"] and x["translation"] for x, y in zip(es["safety"], en["safety"]))
