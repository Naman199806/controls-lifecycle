"""chat_answer job (brief 137, follow-up of brief 117): a Teams or Slack question queued by the API is answered in
the worker and posted as ONE threaded reply. Fake backend and recording replier: no database, no network, no model.
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from ai.features.chat_answer import MachineOption
from worker import jobs_chat as jc

LINE = uuid.UUID("0190d0a8-6a1e-7c2b-9a3e-0000000000a4")
R4 = uuid.UUID("0190d0a8-6a1e-7c2b-9a3e-000000000004")
TENANT = uuid.uuid4()

ANSWER = {
    "fault_code": "F214", "question": "F214 on robot 4", "refused": False, "refusal": None,
    "causes": [], "checks": [],
    "fix_steps": [{"text": "Reseat the J2 encoder connector", "sources": ["fault:1"]},
                  {"text": "Fit the A860-2020-T302, it is compatible", "sources": ["fault:1"]}],
    "parts": [{"catalog_number": "A860-2020-T301", "description": None, "manufacturer": None,
               "lifecycle_status": "active", "lifecycle_source_url": None, "qty_on_shelf": 2, "bins": ["B-14"],
               "why": "named in fault table", "source": "fault:1"}],
    "last_time": [], "safety": [{"key": "loto", "text": "Lock out and tag out the robot first.", "source": "rule"}],
    "citations": [{"id": "fault:1", "kind": "fault_code", "label": "Fault table F214, R-2000iC manual p.12",
                   "document_id": None, "page": 12, "quote": None}],
    "not_covered": None, "ai_status": "used",
}


class Backend:
    def __init__(self, *, mapped=True, machines=True):
        self.grant = SimpleNamespace(install_id=uuid.uuid4(), tenant_id=TENANT, user_id=uuid.uuid4(), platform="slack",
                                     workspace_id="T0RACKLORE1", secret_ref=None,
                                     channel_lines={"C0LINE0004": {"line_id": str(LINE)}} if mapped else {})
        self.machines = machines
        self.seen, self.finished, self.asked = set(), [], []

    def find_install(self, platform, workspace_id):
        return self.grant if workspace_id == "T0RACKLORE1" else None

    def begin(self, grant, *, event_id, channel_id, question, asked_by, line_id):
        if event_id in self.seen:
            return None, []
        self.seen.add(event_id)
        self.asked.append({"question": question, "asked_by": asked_by, "line_id": line_id})
        opts = [MachineOption(str(R4), "Robot 4"), MachineOption(str(uuid.uuid4()), "Robot 5")] if self.machines else []
        return uuid.uuid4(), opts

    def answer(self, grant, machine_id, *, question, fault_code):
        assert machine_id == R4 and fault_code == "F214"
        return ANSWER

    def finish(self, grant, log_id, **kw):
        self.finished.append(kw)


class Replier:
    def __init__(self, fail=False):
        self.replies, self.fail = [], fail

    def user_name(self, job, grant):
        return "Sam Ortiz" if job.platform == "slack" else None

    def send(self, job, grant, text):
        if self.fail:
            raise RuntimeError("slack is down")
        self.replies.append((job.platform, job.reply, text))
        return "1765180801.000200"


def slack_job(**over):
    base = dict(platform="slack", workspace_id="T0RACKLORE1", channel_id="C0LINE0004", event_id="Ev0SYNTH0001",
                text="<@U0RACKBOT> F214 on robot 4", asked_by=None, flavor="slack",
                reply={"channel": "C0LINE0004", "thread_ts": "1765180800.000100", "user": "U0TECH0001"})
    base.update(over)
    return jc.ChatJob(**base)


def run(job, backend=None, replier=None, link_base="https://app.racklore.test"):
    backend, replier = backend or Backend(), replier or Replier()
    status = jc.answer_chat(job, backend=backend, replier=replier, llm=None, link_base=link_base)
    return status, backend, replier


def test_slack_question_gets_one_cited_threaded_reply():
    status, b, r = run(slack_job())
    assert status == "answered"
    ((platform, reply, md),) = r.replies
    assert platform == "slack" and reply["thread_ts"] == "1765180800.000100"
    assert "*Robot 4 · F214*" in md and "Reseat the J2 encoder connector [1]" in md
    assert "[1] Fault table F214, R-2000iC manual p.12" in md
    assert "A860-2020-T301: 2 on the shelf (B-14)" in md
    assert f"<https://app.racklore.test/machines/{R4}?fault=F214|Open in Racklore>" in md
    assert "compatible" not in md.lower() and "safe to install" not in md.lower()   # never says it
    assert b.asked[0]["asked_by"] == "Sam Ortiz" and b.asked[0]["line_id"] == LINE
    done = b.finished[0]
    assert done["status"] == "answered" and done["reply_ref"] == "1765180801.000200" and done["fault_code"] == "F214"


def test_a_retried_job_never_replies_twice():
    b, r = Backend(), Replier()
    run(slack_job(), b, r)
    assert jc.answer_chat(slack_job(), backend=b, replier=r, llm=None, link_base="") is None
    assert len(r.replies) == 1


def test_unknown_workspace_is_ignored():
    status, b, r = run(slack_job(workspace_id="T0OTHER"))
    assert status is None and r.replies == [] and b.finished == []


def test_unmapped_channel_says_so():
    status, b, r = run(slack_job(), Backend(mapped=False))
    assert status == "unmapped" and r.replies[0][2] == jc.UNMAPPED


def test_which_machine():
    status, b, r = run(slack_job(text="<@U0RACKBOT> it stopped again"))
    assert status == "ambiguous" and "Which machine?" in r.replies[0][2] and "Robot 4" in r.replies[0][2]


def test_failed_reply_is_logged_not_raised():
    status, b, _ = run(slack_job(), replier=Replier(fail=True))
    assert status == "failed" and b.finished[0]["status"] == "failed"


def test_no_link_without_a_web_base():
    _, _, r = run(slack_job(), link_base="")
    assert "Open in Racklore" not in r.replies[0][2]


def test_teams_job_uses_its_asker_name_and_markdown():
    job = jc.ChatJob(platform="teams", workspace_id="T0RACKLORE1", channel_id="C0LINE0004", event_id="1765180800123",
                     text="<at>Racklore</at> F214 on robot 4", asked_by="Sam Ortiz", flavor="markdown",
                     reply={"service_url": "https://smba.trafficmanager.net/emea/",
                            "conversation_id": "19:x@thread.tacv2;messageid=1", "reply_to_id": "1765180800123"})
    status, b, r = run(job)
    assert status == "answered" and r.replies[0][0] == "teams" and "**Robot 4 · F214**" in r.replies[0][2]
    assert b.asked[0]["asked_by"] == "Sam Ortiz"


def test_job_from_kwargs_ignores_queue_fields_and_bounds_text():
    job = jc.ChatJob.from_kwargs({"platform": "slack", "workspace_id": "T", "channel_id": "C", "event_id": "E",
                                  "text": "x" * 9000, "asked_by": None, "flavor": "slack", "reply": {"channel": "C"},
                                  "request_id": "r", "tenant_id": "t", "job_id": "j", "unexpected": 1})
    assert len(job.text) == 4000 and job.platform == "slack"
    with pytest.raises(ValueError):
        jc.ChatJob.from_kwargs({"platform": "irc", "workspace_id": "T", "channel_id": "C", "event_id": "E",
                                "text": "", "reply": {}})


# ---- the HTTP replier: only the platforms' documented hosts -------------------------------------------------

def test_teams_reply_refuses_a_service_url_off_the_allow_list():
    rep = jc.HttpReplier(env={"TEAMS_APP_ID": "a", "TEAMS_APP_PASSWORD": "p"}, post=lambda *a, **k: {"id": "x"})
    job = jc.ChatJob(platform="teams", workspace_id="T", channel_id="C", event_id="E", text="hi", asked_by=None,
                     flavor="markdown", reply={"service_url": "https://evil.example/", "conversation_id": "c",
                                               "reply_to_id": "r"})
    with pytest.raises(RuntimeError):
        rep.send(job, SimpleNamespace(secret_ref=None), "text")


def test_slack_reply_posts_in_the_thread_with_the_workspace_token():
    calls = []

    def post(url, payload, headers):
        calls.append((url, payload, headers))
        return {"ok": True, "ts": "1.2"}

    rep = jc.HttpReplier(env={"SLACK_BOT_TOKEN": "xoxb-default", "CHAT_ACME": "xoxb-acme"}, post=post)
    job = slack_job()
    assert rep.send(job, SimpleNamespace(secret_ref="env:CHAT_ACME"), "hello") == "1.2"
    ((url, payload, headers),) = calls
    assert url == "https://slack.com/api/chat.postMessage"
    assert payload == {"channel": "C0LINE0004", "thread_ts": "1765180800.000100", "text": "hello",
                       "unfurl_links": False, "unfurl_media": False}
    assert headers["Authorization"] == "Bearer xoxb-acme"
    rep.send(job, SimpleNamespace(secret_ref=None), "hello")
    assert calls[-1][2]["Authorization"] == "Bearer xoxb-default"


def test_slack_without_a_token_fails_cleanly():
    rep = jc.HttpReplier(env={}, post=lambda *a, **k: {"ok": True})
    with pytest.raises(RuntimeError):
        rep.send(slack_job(), SimpleNamespace(secret_ref=None), "hello")


# ---- the Celery task: status only, never the answer text ----------------------------------------------------

def test_task_runs_through_run_job_and_returns_status_only(monkeypatch):
    b, r = Backend(), Replier()
    monkeypatch.setattr(jc, "default_backend", lambda: b)
    monkeypatch.setattr(jc, "default_replier", lambda: r)
    monkeypatch.setattr(jc, "default_llm", lambda: None)
    monkeypatch.setenv("CHAT_WEB_BASE_URL", "https://app.racklore.test")
    kw = dict(platform="slack", workspace_id="T0RACKLORE1", channel_id="C0LINE0004", event_id="Ev0SYNTH0001",
              text="<@U0RACKBOT> F214 on robot 4", asked_by=None, flavor="slack",
              reply={"channel": "C0LINE0004", "thread_ts": "1765180800.000100", "user": "U0TECH0001"})
    from jobqueue.status import JobStatus, MemoryJobStore, _now, get_store, set_store, uuid7

    set_store(MemoryJobStore())
    try:
        jid = uuid7()
        get_store().put(JobStatus(job_id=jid, state="queued", request_id="req-1", created_at=_now(), updated_at=_now(),
                                  kind=jc.KIND, tenant_id=str(TENANT)))
        out = jc.chat_answer.apply(kwargs={**kw, "request_id": "req-1", "tenant_id": str(TENANT), "job_id": jid}).get()
        assert out == {"ok": True}
        st = get_store().get(jid)
        assert st.state == "succeeded" and st.result == {"status": "answered", "platform": "slack"}
    finally:
        set_store(None)
    assert len(r.replies) == 1


def test_kind_name():
    assert jc.KIND == "chat_answer"
