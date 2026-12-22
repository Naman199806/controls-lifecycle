"""Teams and Slack bot routes (brief 117). Recorded (synthetic) payloads, no network: request verification,
"answers only when asked", threaded replies through a recording sender, retry safety. The full flow on a real
Postgres with RLS runs when STORE_TEST_DATABASE_URL is set."""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import chat

REPO = Path(__file__).resolve().parents[3]
FIX = Path(__file__).parent / "fixtures" / "chat"
SECRET = "synthetic-signing-secret-0001"
APP_ID = "00000000-0000-0000-0000-00000000b0b0"
LINE = uuid.UUID("0190d0a8-6a1e-7c2b-9a3e-0000000000a4")
R4 = uuid.UUID("0190d0a8-6a1e-7c2b-9a3e-000000000004")
TEAMS_TENANT = "11111111-2222-3333-4444-555555555555"
TEAMS_CHANNEL = "19:line4synthetic@thread.tacv2"


def raw(name: str) -> bytes:
    return (FIX / name).read_bytes()


def signed(body: bytes, *, secret=SECRET, ts=None) -> dict[str, str]:
    ts = str(int(time.time()) if ts is None else ts)
    return {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": chat.slack_signature(secret, ts, body),
            "Content-Type": "application/json"}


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
    def __init__(self):
        self.installs = {
            ("slack", "T0RACKLORE1"): SimpleNamespace(install_id=uuid.uuid4(), tenant_id=uuid.uuid4(), user_id=uuid.uuid4(),
                                                      platform="slack", workspace_id="T0RACKLORE1", secret_ref=None,
                                                      channel_lines={"C0LINE0004": {"line_id": str(LINE)}}),
            ("teams", TEAMS_TENANT): SimpleNamespace(install_id=uuid.uuid4(), tenant_id=uuid.uuid4(), user_id=uuid.uuid4(),
                                                     platform="teams", workspace_id=TEAMS_TENANT, secret_ref=None,
                                                     channel_lines={TEAMS_CHANNEL: {"line_id": str(LINE)}}),
        }
        self.seen, self.finished, self.asked = set(), [], []

    def find_install(self, platform, workspace_id):
        return self.installs.get((platform, workspace_id))

    def begin(self, grant, *, event_id, channel_id, question, asked_by, line_id):
        if (grant.install_id, event_id) in self.seen:
            return None, []
        self.seen.add((grant.install_id, event_id))
        self.asked.append({"question": question, "asked_by": asked_by, "line_id": line_id})
        from ai.features.chat_answer import MachineOption
        return uuid.uuid4(), [MachineOption(str(R4), "Robot 4"), MachineOption(str(uuid.uuid4()), "Robot 5")]

    def answer(self, grant, machine_id, *, question, fault_code):
        assert machine_id == R4 and fault_code == "F214"
        return ANSWER

    def finish(self, grant, log_id, **kw):
        self.finished.append(kw)


class Sender:
    def __init__(self):
        self.replies = []

    def slack_user_name(self, bot_token, user_id):
        return "Sam Ortiz"

    def slack_reply(self, bot_token, channel, thread_ts, text):
        self.replies.append(("slack", bot_token, channel, thread_ts, text))
        return "1765180801.000200"

    def teams_reply(self, service_url, conversation_id, reply_to_id, text):
        self.replies.append(("teams", service_url, conversation_id, reply_to_id, text))
        return "1765180801999"


KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def teams_jwt(*, aud=APP_ID, iss=chat.BOTFRAMEWORK_ISSUER, service="https://smba.trafficmanager.net/emea/",
              key=KEY, exp=None):
    claims = {"iss": iss, "aud": aud, "serviceUrl": service, "nbf": int(time.time()) - 10,
              "exp": int(time.time()) + 3600 if exp is None else exp}
    return "Bearer " + jwt.encode(claims, key, algorithm="RS256")


@pytest.fixture
def client(monkeypatch):
    for k, v in {"SLACK_SIGNING_SECRET": SECRET, "SLACK_BOT_TOKEN": "xoxb-synthetic", "TEAMS_APP_ID": APP_ID,
                 "CHAT_WEB_BASE_URL": "https://app.racklore.test", "CHAT_ASKS_PER_MIN": "100"}.items():
        monkeypatch.setenv(k, v)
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
    c.backend, c.sender = backend, sender
    yield c
    chat.get_chat_settings.cache_clear()


# ---- Slack: signature ----------------------------------------------------------------------------

def test_slack_documented_signature_example():
    """The worked example in Slack's 'Verifying requests from Slack' guide."""
    body = (b"token=xyzz0WbapA4vBCDEFasx0q6G&team_id=T1DC2JH3J&team_domain=testteamnow&channel_id=G8PSS9T3V&"
            b"channel_name=foobar&user_id=U2CERLKJA&user_name=roadrunner&command=%2Fwebhook-collect&text=&"
            b"response_url=https%3A%2F%2Fhooks.slack.com%2Fcommands%2FT1DC2JH3J%2F397700885554%2F96rGlfmibIGlgcZRskXaIFfN&"
            b"trigger_id=398738663015.47445629121.803a0bc887a14d10d2c447fce8b6703c")
    sig = "v0=a2114d57b48eac39b9ad189dd8316235a7b4a8d21a10bd27519666489c69b503"
    assert chat.verify_slack("8f742231b10e8888abcd99yyyzzz85a5", "1531420618", sig, body, now=1531420618)
    assert not chat.verify_slack("8f742231b10e8888abcd99yyyzzz85a5", "1531420618", sig, body + b"x", now=1531420618)
    assert not chat.verify_slack("8f742231b10e8888abcd99yyyzzz85a5", "1531420618", sig, body, now=1531420618 + 301)
    assert not chat.verify_slack("", "1531420618", sig, body, now=1531420618)


def test_slack_unsigned_or_stale_is_refused(client):
    body = raw("slack_app_mention.json")
    assert client.post("/chat/slack/events", content=body).status_code == 401
    assert client.post("/chat/slack/events", content=body, headers=signed(body, secret="wrong")).status_code == 401
    old = signed(body, ts=int(time.time()) - 600)
    assert client.post("/chat/slack/events", content=body, headers=old).status_code == 401
    assert client.sender.replies == []


def test_slack_url_verification(client):
    body = raw("slack_url_verification.json")
    r = client.post("/chat/slack/events", content=body, headers=signed(body))
    assert r.status_code == 200 and r.json() == {"challenge": json.loads(body)["challenge"]}


# ---- Slack: the answer ---------------------------------------------------------------------------

def test_slack_mention_gets_a_cited_threaded_reply(client):
    body = raw("slack_app_mention.json")
    r = client.post("/chat/slack/events", content=body, headers=signed(body))
    assert r.status_code == 200
    assert len(client.sender.replies) == 1
    platform, token, channel, thread, md = client.sender.replies[0]
    assert (platform, token, channel, thread) == ("slack", "xoxb-synthetic", "C0LINE0004", "1765180800.000100")
    assert "*Robot 4 · F214*" in md and "Reseat the J2 encoder connector [1]" in md
    assert "[1] Fault table F214, R-2000iC manual p.12" in md
    assert "A860-2020-T301: 2 on the shelf (B-14)" in md
    assert "<https://app.racklore.test/machines/" + str(R4) + "?fault=F214|Open in Racklore>" in md
    assert "compatible" not in md.lower() and "safe to install" not in md.lower()
    assert client.backend.asked[0]["asked_by"] == "Sam Ortiz"
    done = client.backend.finished[0]
    assert done["fault_code"] == "F214" and done["reply_ref"] == "1765180801.000200"
    assert done["answer"]["citations"][0]["label"].startswith("Fault table F214")
    assert done["answer"]["status"] == "answered"


def test_slack_retry_answers_once(client):
    body = raw("slack_app_mention.json")
    h = signed(body)
    client.post("/chat/slack/events", content=body, headers=h)
    client.post("/chat/slack/events", content=body, headers={**h, "X-Slack-Retry-Num": "1",
                                                              "X-Slack-Retry-Reason": "http_timeout"})
    assert len(client.sender.replies) == 1


def test_slack_bots_and_plain_messages_are_ignored(client):
    body = raw("slack_bot_message.json")
    assert client.post("/chat/slack/events", content=body, headers=signed(body)).status_code == 200
    d = json.loads(raw("slack_app_mention.json"))
    d["event"]["type"] = "message"                     # not addressed to the bot: it stays quiet
    plain = json.dumps(d).encode()
    assert client.post("/chat/slack/events", content=plain, headers=signed(plain)).status_code == 200
    assert client.sender.replies == []


def test_slack_unknown_workspace_and_unmapped_channel(client):
    d = json.loads(raw("slack_app_mention.json"))
    d["team_id"] = "T0SOMEONEELSE"
    b1 = json.dumps(d).encode()
    client.post("/chat/slack/events", content=b1, headers=signed(b1))
    assert client.sender.replies == []                 # not our customer: silent
    d = json.loads(raw("slack_app_mention.json"))
    d["event"]["channel"], d["event_id"] = "C0RANDOM", "Ev0SYNTH0099"
    b2 = json.dumps(d).encode()
    client.post("/chat/slack/events", content=b2, headers=signed(b2))
    assert len(client.sender.replies) == 1 and "not linked to a line" in client.sender.replies[0][4]
    assert client.backend.finished[-1]["answer"]["text"] == chat.UNMAPPED


def test_slack_which_machine(client):
    d = json.loads(raw("slack_app_mention.json"))
    d["event"]["text"], d["event_id"] = "<@U0RACKBOT> F214 on the robot", "Ev0SYNTH0100"
    b = json.dumps(d).encode()
    client.post("/chat/slack/events", content=b, headers=signed(b))
    md = client.sender.replies[0][4]
    assert md.startswith("Which machine?") and "Robot 4" in md and "Robot 5" in md


def test_rate_limit_per_workspace(client, monkeypatch):
    monkeypatch.setenv("CHAT_ASKS_PER_MIN", "1")
    chat.get_chat_settings.cache_clear()
    chat._bucket.cache_clear()
    for i in range(3):
        d = json.loads(raw("slack_app_mention.json"))
        d["event_id"] = f"Ev0RATE{i}"
        b = json.dumps(d).encode()
        client.post("/chat/slack/events", content=b, headers=signed(b))
    assert len(client.sender.replies) == 1


# ---- Teams ---------------------------------------------------------------------------------------

def test_teams_mention_gets_a_reply_to_the_message(client):
    body = raw("teams_message.json")
    r = client.post("/chat/teams/messages", content=body, headers={"Authorization": teams_jwt(),
                                                                   "Content-Type": "application/json"})
    assert r.status_code == 200, r.text
    platform, service, conv, reply_to, md = client.sender.replies[0]
    assert (platform, service) == ("teams", "https://smba.trafficmanager.net/emea/")
    assert conv == "19:line4synthetic@thread.tacv2;messageid=1765180800123" and reply_to == "1765180800123"
    assert "**Robot 4 · F214**" in md and "Reseat the J2 encoder connector [1]" in md
    assert f"[Open in Racklore](https://app.racklore.test/machines/{R4}?fault=F214)" in md
    assert client.backend.asked[0]["asked_by"] == "Sam Ortiz"


@pytest.mark.parametrize("auth", [
    # tokens are made when the test runs: their times are read from the clock
    lambda: None, lambda: "Basic abc", lambda: teams_jwt(aud="someone-else"),
    lambda: teams_jwt(iss="https://evil.example.com"), lambda: teams_jwt(key=OTHER_KEY),
    lambda: teams_jwt(exp=int(time.time()) - 3600),
    lambda: teams_jwt(service="https://smba.trafficmanager.net/amer/"),   # claim does not match the activity
], ids=["none", "basic", "wrong-audience", "wrong-issuer", "wrong-key", "expired", "wrong-service"])
def test_teams_unverified_is_refused(client, auth):
    auth = auth()
    body = raw("teams_message.json")
    h = {"Content-Type": "application/json", **({"Authorization": auth} if auth else {})}
    assert client.post("/chat/teams/messages", content=body, headers=h).status_code == 401
    assert client.sender.replies == []


def test_teams_non_messages_and_chats_are_quiet(client):
    d = json.loads(raw("teams_message.json"))
    d["type"] = "conversationUpdate"
    b = json.dumps(d).encode()
    assert client.post("/chat/teams/messages", content=b, headers={"Authorization": teams_jwt()}).status_code == 200
    d = json.loads(raw("teams_message.json"))
    d["channelData"] = {"tenant": {"id": TEAMS_TENANT}}            # a 1:1 chat: no channel
    b = json.dumps(d).encode()
    assert client.post("/chat/teams/messages", content=b, headers={"Authorization": teams_jwt()}).status_code == 200
    assert client.sender.replies == []


def test_service_url_allow_list():
    assert chat.safe_service_url("https://smba.trafficmanager.net/emea/") == "https://smba.trafficmanager.net/emea/"
    assert chat.safe_service_url("https://smba.trafficmanager.net/amer") == "https://smba.trafficmanager.net/amer/"
    for bad in ("http://smba.trafficmanager.net/emea/", "https://evil.example.com/", "https://169.254.169.254/", None):
        assert chat.safe_service_url(bad) is None


def test_platform_routes_post_only_replies():
    """The sender has exactly three methods: a name lookup and two threaded replies. Nothing posts elsewhere."""
    assert {m for m in dir(chat.HttpChatSender) if not m.startswith("_")} == \
        {"slack_user_name", "slack_reply", "teams_reply"}


# ---- the real store ----------------------------------------------------------------------------------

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
        raw_conn = conn.connection.driver_connection
        if raw_conn.execute("select to_regclass('public.chat_install')").fetchone()[0] is None:
            if raw_conn.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw_conn.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0049_embed_and_chat.sql"]
            for f in files:
                raw_conn.execute(f.read_text(encoding="utf-8"))
            raw_conn.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def _tenant(engine, name):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("update tenant_ai_setting set ai_off = false where tenant_id = :t"), {"t": tid})  # new ones start off (0323)
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


def test_db_flow_install_map_ask_log(engine, monkeypatch, tmp_path):
    import store
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, ToolCall
    from jobqueue import LocalDocumentStore, configure_documents
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    for k, v in {"SLACK_SIGNING_SECRET": SECRET, "SLACK_BOT_TOKEN": "", "CHAT_SLACK_TOKEN_ACME": "xoxb-acme",
                 "CHAT_WEB_BASE_URL": "https://app.racklore.test"}.items():
        monkeypatch.setenv(k, v)
    chat.get_chat_settings.cache_clear()
    chat._bucket.cache_clear()
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(chat, "get_engine", lambda: engine)
    for name in ("lines", "machines", "devices", "risk_scores", "catalog", "storeroom", "fault_codes", "llm_call_log"):
        monkeypatch.setattr(store, name, __import__(f"store.{name}", fromlist=["x"]), raising=False)
    configure_documents(LocalDocumentStore(tmp_path))
    a, b = _tenant(engine, "Chat A"), _tenant(engine, "Chat B")
    fault_id = uuid.uuid4()
    with tenant_session(engine, *a) as s:
        line = lines.create(s, plants.create(s, f"Chat plant {uuid.uuid4().hex[:5]}").id, "Line 4")
        r4 = machines.create(s, line.id, "Robot 4")
        machines.create(s, line.id, "Robot 5")
        s.conn.execute(text("insert into fault_code (id, tenant_id, machine_id, code, code_key, meaning, remedy, page, "
                            "quote, origin) values (:i, :t, :m, 'F214', 'F214', 'Pulse coder disconnected', "
                            "'Reseat the J2 encoder connector', 12, 'F214 Pulse coder disconnected', 'rule')"),
                       {"i": fault_id, "t": a[0], "m": r4.id})
    team = f"T{uuid.uuid4().hex[:10].upper()}"
    c, who = make_client(chat.router)
    who.current = principal(tenant=a[0], user=a[1], scopes=frozenset({"plant:read", "plant:write"}))
    inst = c.post("/chat/installs", json={"platform": "slack", "workspace_id": team, "workspace_name": "Acme",
                                          "secret_ref": "env:CHAT_SLACK_TOKEN_ACME"})
    assert inst.status_code == 201, inst.text
    iid = inst.json()["id"]
    m = c.post(f"/chat/installs/{iid}/channels", json={"channel_id": "C0LINE0004", "line_id": str(line.id),
                                                       "name": "#line-4"})
    assert m.status_code == 200 and m.json()["channels"][0]["line_id"] == str(line.id)
    assert c.post("/chat/installs", json={"platform": "slack", "workspace_id": "bad id!"}).status_code == 422

    llm = FakeLLM([
        LLMResponse(tool_calls=[ToolCall("c0", "lookup_fault_code", {"code": "F214"})], model="fake-1"),
        LLMResponse(text=json.dumps({"causes": [], "checks": [], "parts": [], "not_covered": None,
                                     "fix_steps": [{"text": "Reseat the J2 encoder connector",
                                                    "sources": [f"fault:{fault_id}"]}]}), model="fake-1"),
    ])
    sender = Sender()
    c.app.dependency_overrides[chat.get_chat_sender] = lambda: sender
    c.app.dependency_overrides[chat.get_chat_llm] = lambda: llm
    d = json.loads(raw("slack_app_mention.json"))
    d["team_id"] = team
    body = json.dumps(d).encode()
    r = c.post("/chat/slack/events", content=body, headers=signed(body))
    assert r.status_code == 200
    assert len(sender.replies) == 1, sender.replies
    _, token, channel, thread, md = sender.replies[0]
    assert token == "xoxb-acme" and thread == "1765180800.000100"
    assert "Reseat the J2 encoder connector [1]" in md and "[1] Fault table F214" in md
    c.post("/chat/slack/events", content=body, headers=signed(body))          # Slack retries: one reply
    assert len(sender.replies) == 1
    log = c.get("/chat/log").json()["items"]
    assert len(log) == 1 and log[0]["status"] == "answered" and log[0]["asked_by"] == "Sam Ortiz"
    assert log[0]["machine_id"] == str(r4.id) and log[0]["fault_code"] == "F214" and log[0]["answer_id"]
    who.current = principal(tenant=b[0], user=b[1], scopes=frozenset({"plant:read", "plant:write"}))
    assert c.get("/chat/log").json()["items"] == [] and c.get("/chat/installs").json()["items"] == []
    assert c.post(f"/chat/installs/{iid}/status", json={"status": "disabled"}).status_code == 404
    who.current = principal(tenant=a[0], user=a[1], scopes=frozenset({"plant:read", "plant:write"}))
    assert c.post(f"/chat/installs/{iid}/status", json={"status": "disabled"}).json()["status"] == "disabled"
    d["event_id"] = "Ev0AFTERDISABLE"
    body = json.dumps(d).encode()
    c.post("/chat/slack/events", content=body, headers=signed(body))
    assert len(sender.replies) == 1                                            # disabled: silent
