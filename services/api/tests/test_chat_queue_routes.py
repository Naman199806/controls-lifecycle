"""Teams and Slack answers as ``chat_answer`` jobs (brief 137, follow-up of brief 117).

With ``CHAT_ANSWER_QUEUE=1`` and the kind registered in jobqueue KINDS, a verified @mention is acknowledged at once
and the answer runs in the worker, so it can outlive the platform's webhook timeout (Slack: 3 s) and an API
restart. A platform retry of the same event maps to the same job (idempotency key). Without the setting, without
the kind, or when the queue refuses, the API answers as before (background task). Recorded synthetic payloads only.
"""
from __future__ import annotations

import json

import pytest

from api.routes import chat
from test_chat_routes import (APP_ID, KEY, TEAMS_CHANNEL, TEAMS_TENANT, Backend, Sender, raw, signed,  # noqa: F401
                              teams_jwt)


@pytest.fixture
def queued(monkeypatch):
    import jobqueue.client
    from jobqueue import set_dispatcher
    from jobqueue.status import MemoryJobStore, set_store

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.errors import ErrorMiddleware, install_error_handlers

    for k, v in {"SLACK_SIGNING_SECRET": "synthetic-signing-secret-0001", "SLACK_BOT_TOKEN": "xoxb-synthetic",
                 "TEAMS_APP_ID": APP_ID, "CHAT_WEB_BASE_URL": "https://app.racklore.test", "CHAT_ASKS_PER_MIN": "100",
                 "CHAT_ANSWER_QUEUE": "1"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(jobqueue.client, "KINDS", (*jobqueue.client.KINDS, chat.CHAT_JOB_KIND))
    sent: list = []
    set_store(MemoryJobStore())
    set_dispatcher(lambda kind, kw: sent.append((kind, kw)))
    chat.get_chat_settings.cache_clear()
    chat._bucket.cache_clear()
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(chat.router)
    backend, sender = Backend(), Sender()
    app.dependency_overrides[chat.get_chat_backend] = lambda: backend
    app.dependency_overrides[chat.get_chat_sender] = lambda: sender
    app.dependency_overrides[chat.get_chat_llm] = lambda: None
    app.dependency_overrides[chat.get_teams_keys] = lambda: (lambda token: KEY.public_key())
    c = TestClient(app, raise_server_exceptions=False)
    c.backend, c.sender, c.sent = backend, sender, sent
    yield c
    set_dispatcher(None)
    set_store(None)
    chat.get_chat_settings.cache_clear()


def test_slack_mention_is_queued_not_answered_inline(queued):
    body = raw("slack_app_mention.json")
    r = queued.post("/chat/slack/events", content=body, headers=signed(body))
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert queued.sender.replies == [] and queued.backend.finished == []          # the worker answers
    ((kind, kw),) = queued.sent
    grant = queued.backend.installs[("slack", "T0RACKLORE1")]
    assert kind == "chat_answer" and kw["tenant_id"] == str(grant.tenant_id)
    ev = json.loads(body)["event"]
    assert kw["platform"] == "slack" and kw["workspace_id"] == "T0RACKLORE1" and kw["channel_id"] == "C0LINE0004"
    assert kw["text"] == ev["text"] and kw["flavor"] == "slack"
    assert kw["reply"] == {"channel": "C0LINE0004", "thread_ts": "1765180800.000100", "user": ev["user"]}
    assert kw["event_id"] and kw["job_id"] and "secret" not in json.dumps(kw).lower()
    assert "xoxb" not in json.dumps(kw)                                              # tokens never ride the queue


def test_slack_retry_maps_to_the_same_job(queued):
    body = raw("slack_app_mention.json")
    h = signed(body)
    queued.post("/chat/slack/events", content=body, headers=h)
    queued.post("/chat/slack/events", content=body, headers={**h, "X-Slack-Retry-Num": "1"})
    assert len(queued.sent) == 1


def test_teams_mention_is_queued_with_its_reply_target(queued):
    body = raw("teams_message.json")
    act = json.loads(body)
    r = queued.post("/chat/teams/messages", content=body,
                    headers={"Authorization": teams_jwt(service=act["serviceUrl"]), "Content-Type": "application/json"})
    assert r.status_code == 200
    ((kind, kw),) = queued.sent
    assert kind == "chat_answer" and kw["platform"] == "teams" and kw["workspace_id"] == TEAMS_TENANT
    assert kw["channel_id"] == TEAMS_CHANNEL and kw["flavor"] == "markdown"
    assert kw["reply"]["service_url"].startswith("https://smba.trafficmanager.net/")
    assert kw["reply"]["conversation_id"] == act["conversation"]["id"] and kw["reply"]["reply_to_id"] == act["id"]
    assert kw["asked_by"] == act["from"]["name"]
    assert queued.sender.replies == []


def test_unknown_workspace_queues_nothing(queued):
    body = raw("slack_app_mention.json").replace(b"T0RACKLORE1", b"T0SOMEONEELSE")
    assert queued.post("/chat/slack/events", content=body, headers=signed(body)).status_code == 200
    assert queued.sent == [] and queued.sender.replies == []


def test_rate_limit_applies_before_queueing(queued, monkeypatch):
    monkeypatch.setenv("CHAT_ASKS_PER_MIN", "1")
    chat.get_chat_settings.cache_clear()
    for i in range(3):
        body = raw("slack_app_mention.json").replace(b"Ev0SYNTH0001", f"Ev0SYNTH000{i + 5}".encode())
        body = body.replace(b"1765180800.000100", f"1765180800.00010{i + 5}".encode())
        queued.post("/chat/slack/events", content=body, headers=signed(body))
    assert len(queued.sent) == 1


def test_queue_refusing_falls_back_to_answering_inline(queued):
    from jobqueue import set_dispatcher

    def boom(kind, kw):
        raise ConnectionError("broker down")

    set_dispatcher(boom)
    body = raw("slack_app_mention.json")
    assert queued.post("/chat/slack/events", content=body, headers=signed(body)).status_code == 200
    assert len(queued.sender.replies) == 1                                          # answered by the API itself


def test_kind_not_registered_answers_inline(queued, monkeypatch):
    import jobqueue.client

    monkeypatch.setattr(jobqueue.client, "KINDS", tuple(k for k in jobqueue.client.KINDS if k != chat.CHAT_JOB_KIND))
    body = raw("slack_app_mention.json")
    queued.post("/chat/slack/events", content=body, headers=signed(body))
    assert queued.sent == [] and len(queued.sender.replies) == 1


def test_setting_off_answers_inline(queued, monkeypatch):
    monkeypatch.setenv("CHAT_ANSWER_QUEUE", "0")
    chat.get_chat_settings.cache_clear()
    body = raw("slack_app_mention.json")
    queued.post("/chat/slack/events", content=body, headers=signed(body))
    assert queued.sent == [] and len(queued.sender.replies) == 1
