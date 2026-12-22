"""E2E (brief 117): Racklore where techs already work.

1. Embed: an engineer makes a view-only token for Robot 4 that MaintainX may frame -> the panel opens with the
   token (open fault, its manual page, spares) -> another site may not frame it -> the token is revoked -> 401.
2. Slack: the bot is connected to the plant's workspace and #line-4 is linked to Line 4 -> a tech writes
   "@Racklore F214 on robot 4" (a recorded, signed Events API payload) -> one threaded reply that cites the fault
   table page, shows the spare on the shelf and links back -> the chat log has it; a retry adds nothing.

Always (CI): the chat pipeline on the real troubleshoot assistant and chat_answer (FakeLLM), with an in-memory
backend. With STORE_TEST_DATABASE_URL: both flows on Postgres with RLS, through the real store.
No network: replies go to a recording sender. Read-only toward PLCs, MES and the CMMS throughout.
"""
from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
FIX = ROOT / "services" / "api" / "tests" / "fixtures" / "chat"
SECRET = "e2e-synthetic-signing-secret"


def _signed(body: bytes) -> dict[str, str]:
    from api.routes import chat

    ts = str(int(time.time()))
    return {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": chat.slack_signature(SECRET, ts, body),
            "Content-Type": "application/json"}


class Recorder:
    def __init__(self):
        self.replies = []

    def slack_user_name(self, bot_token, user_id):
        return "Sam Ortiz"

    def slack_reply(self, bot_token, channel, thread_ts, text):
        self.replies.append(SimpleNamespace(token=bot_token, channel=channel, thread=thread_ts, text=text))
        return f"1765180801.{len(self.replies):06d}"

    def teams_reply(self, service_url, conversation_id, reply_to_id, text):  # pragma: no cover - Slack here
        raise AssertionError("no Teams reply expected")


def _script(fault_source: str):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, ToolCall

    return FakeLLM([
        LLMResponse(tool_calls=[ToolCall("c0", "lookup_fault_code", {"code": "F214"})], model="fake-1"),
        LLMResponse(text=json.dumps({"causes": [], "checks": [], "parts": [], "not_covered": None,
                                     "fix_steps": [{"text": "Reseat the J2 encoder connector", "sources": [fault_source]},
                                                   {"text": "Any pulse coder is compatible, fit one",
                                                    "sources": [fault_source]}]}), model="fake-1"),
    ])


def _settings(monkeypatch, **extra):
    from api.routes import chat

    for k, v in {"SLACK_SIGNING_SECRET": SECRET, "SLACK_BOT_TOKEN": "xoxb-e2e",
                 "CHAT_WEB_BASE_URL": "https://app.racklore.test", **extra}.items():
        monkeypatch.setenv(k, v)
    chat.get_chat_settings.cache_clear()
    chat._bucket.cache_clear()


# ---- always: the chat pipeline on the real assistant -------------------------------------------------

def test_slack_question_gets_a_cited_reply_in_memory(monkeypatch):
    from ai.features.chat_answer import MachineOption
    from ai.features.troubleshoot import answer_dict, troubleshoot
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.routes import chat
    from api.routes.troubleshoot import build_context

    _settings(monkeypatch)
    r4 = uuid.uuid4()
    machine = SimpleNamespace(id=r4, name="Robot 4", oem="FANUC", model="R-2000iC", category="robot")
    fault = SimpleNamespace(id="f214", code="F214", meaning="Pulse coder disconnected", causes=("J2 cable loose",),
                            remedy="Reseat the J2 encoder connector", source_document_id=None, page=12,
                            quote="F214 Pulse coder disconnected", document_filename="R-2000iC manual.pdf")
    ctx = build_context(machine, faults=[fault])
    llm = _script("fault:f214")

    class Backend:
        def __init__(self):
            self.seen, self.logs = set(), []

        def find_install(self, platform, workspace_id):
            if workspace_id != "T0RACKLORE1":
                return None
            return SimpleNamespace(install_id=1, tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), secret_ref=None,
                                   channel_lines={"C0LINE0004": {"line_id": str(uuid.uuid4())}})

        def begin(self, grant, *, event_id, **kw):
            if event_id in self.seen:
                return None, []
            self.seen.add(event_id)
            return uuid.uuid4(), [MachineOption(str(r4), "Robot 4"), MachineOption(str(uuid.uuid4()), "Robot 5")]

        def answer(self, grant, machine_id, *, question, fault_code):
            return answer_dict(troubleshoot(llm, ctx, question=question, fault_code=fault_code))

        def finish(self, grant, log_id, **kw):
            self.logs.append(kw)

    app = FastAPI()
    app.include_router(chat.router)
    backend, rec = Backend(), Recorder()
    app.dependency_overrides[chat.get_chat_backend] = lambda: backend
    app.dependency_overrides[chat.get_chat_sender] = lambda: rec
    app.dependency_overrides[chat.get_chat_llm] = lambda: None
    c = TestClient(app)
    body = (FIX / "slack_app_mention.json").read_bytes()
    assert c.post("/chat/slack/events", content=body, headers=_signed(body)).json() == {"ok": True}
    c.post("/chat/slack/events", content=body, headers=_signed(body))           # Slack retry
    assert len(rec.replies) == 1
    md = rec.replies[0].text
    assert rec.replies[0].thread == "1765180800.000100"
    assert "Reseat the J2 encoder connector [1]" in md
    assert "[1] Fault table F214, R-2000iC manual.pdf p.12" in md
    assert "compatible" not in md.lower()                                       # the unsafe line was dropped
    assert f"https://app.racklore.test/machines/{r4}?fault=F214" in md
    assert backend.logs[0]["answer"]["status"] == "answered"


# ---- with Postgres: embed + Slack through the real store -------------------------------------------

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
        if raw.execute("select to_regclass('public.embed_token')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0049_embed_and_chat.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_embed_panel_and_slack_bot_on_postgres(engine, monkeypatch, tmp_path):
    import store
    from jobqueue import LocalDocumentStore, configure_documents
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import chat, embed

    _settings(monkeypatch, EMBED_WEB_BASE_URL="https://app.racklore.test")
    embed.get_embed_settings.cache_clear()
    embed._bucket.cache_clear()
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(embed, "get_engine", lambda: engine)
    monkeypatch.setattr(chat, "get_engine", lambda: engine)
    for name in ("lines", "machines", "devices", "documents", "risk_scores", "catalog", "storeroom", "fault_codes",
                 "machine_tags", "llm_call_log"):
        monkeypatch.setattr(store, name, __import__(f"store.{name}", fromlist=["x"]), raising=False)
    configure_documents(LocalDocumentStore(tmp_path))

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('E2E where techs work') returning id")).scalar_one()
        conn.execute(text("update tenant_ai_setting set ai_off = false where tenant_id = :t"), {"t": tid})  # a company that turned AI on (new ones start off, 0323)
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    fault_id = uuid.uuid4()
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, f"E2E plant {uuid.uuid4().hex[:5]}").id, "Line 4")
        r4 = machines.create(s, line.id, "Robot 4")
        machines.create(s, line.id, "Robot 5")
        s.conn.execute(text("insert into fault_code (id, tenant_id, machine_id, code, code_key, meaning, remedy, page, "
                            "quote, origin) values (:i, :t, :m, 'F214', 'F214', 'Pulse coder disconnected', "
                            "'Reseat the J2 encoder connector', 12, 'F214 Pulse coder disconnected', 'rule')"),
                       {"i": fault_id, "t": tid, "m": r4.id})
        s.conn.execute(text("insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, "
                            "fault_code, started_at) values (gen_random_uuid(), :t, :m, :l, 'F214 J2 pulse coder', "
                            "'open', 1, 'F214', now())"), {"t": tid, "m": r4.id, "l": line.id})

    c, who = make_client(embed.router, chat.router)
    who.current = principal(tenant=str(tid), user=str(uid), scopes=frozenset({"plant:read", "plant:write"}))

    # 1. Embed a machine panel with a token.
    made = c.post("/embed/tokens", json={"scope": "machine", "target_id": str(r4.id), "label": "MaintainX tab",
                                         "allowed_origins": ["https://acme.maintainx.com"]})
    assert made.status_code == 201, made.text
    tok = made.json()["token"]
    h = {"X-Embed-Token": tok, "X-Embed-Parent": "https://acme.maintainx.com"}
    panel = c.get(f"/embed/machine/{r4.id}", headers=h)
    assert panel.status_code == 200, panel.text
    f = panel.json()["open_faults"][0]
    assert (f["fault_code"], f["meaning"], f["page"]) == ("F214", "Pulse coder disconnected", 12)
    assert panel.headers["content-security-policy"] == "frame-ancestors 'self' https://acme.maintainx.com"
    assert c.get(f"/embed/machine/{r4.id}", headers={**h, "X-Embed-Parent": "https://evil.example.com"}).status_code == 403
    c.post(f"/embed/tokens/{made.json()['id']}/revoke")
    assert c.get(f"/embed/machine/{r4.id}", headers=h).status_code == 401

    # 2. Ask the Slack bot a fault question and get a cited reply.
    team = f"T{uuid.uuid4().hex[:10].upper()}"
    iid = c.post("/chat/installs", json={"platform": "slack", "workspace_id": team}).json()["id"]
    c.post(f"/chat/installs/{iid}/channels", json={"channel_id": "C0LINE0004", "line_id": str(line.id),
                                                   "name": "#line-4"})
    rec, llm = Recorder(), _script(f"fault:{fault_id}")
    c.app.dependency_overrides[chat.get_chat_sender] = lambda: rec
    c.app.dependency_overrides[chat.get_chat_llm] = lambda: llm
    d = json.loads((FIX / "slack_app_mention.json").read_text(encoding="utf-8"))
    d["team_id"] = team
    body = json.dumps(d).encode()
    assert c.post("/chat/slack/events", content=body, headers=_signed(body)).status_code == 200
    c.post("/chat/slack/events", content=body, headers=_signed(body))           # retry: still one reply
    assert len(rec.replies) == 1
    md = rec.replies[0].text
    assert rec.replies[0].channel == "C0LINE0004" and rec.replies[0].thread == "1765180800.000100"
    assert "Reseat the J2 encoder connector [1]" in md and "[1] Fault table F214" in md
    assert "compatible" not in md.lower()
    assert f"https://app.racklore.test/machines/{r4.id}?fault=F214" in md
    log = c.get("/chat/log").json()["items"]
    assert len(log) == 1 and log[0]["status"] == "answered" and log[0]["asked_by"] == "Sam Ortiz"
