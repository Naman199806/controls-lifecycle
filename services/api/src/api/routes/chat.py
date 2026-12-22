"""Racklore in Teams and Slack (brief 117): a tech asks in the line's channel, the bot replies in the thread.

Engineers (JWT):
POST   /chat/installs                         connect a Slack workspace (team id) or Teams tenant to this company
GET    /chat/installs
POST   /chat/installs/{id}/channels           this channel asks about this line
DELETE /chat/installs/{id}/channels?channel_id=
POST   /chat/installs/{id}/status             active | disabled
GET    /chat/log                              what was asked and what the bot replied, newest first

Platforms (no login; each request is verified):
POST /chat/slack/events      Slack Events API. X-Slack-Signature = v0=HMAC-SHA256(signing secret,
                             "v0:{X-Slack-Request-Timestamp}:{raw body}"), timestamp within 5 minutes.
                             Only `app_mention` events are answered (the bot answers only when asked).
POST /chat/teams/messages    Bot Framework activity. Authorization: Bearer JWT signed by the Bot Framework
                             (RS256, issuer https://api.botframework.com, audience = our app id, serviceUrl claim
                             = the activity's serviceUrl). In a channel Teams sends the bot only messages that
                             @mention it.

Each platform request is acknowledged at once; the answer runs after the response and is posted as a reply in the
asker's thread. With ``CHAT_ANSWER_QUEUE=1`` (and the ``chat_answer`` kind registered in jobqueue KINDS) it runs as a
``chat_answer`` job in the worker, so it outlives the webhook timeout and an API restart, and a platform retry of the
same event maps to the same job (idempotency key); otherwise, or when the queue refuses, it runs here as a FastAPI
background task. Either way the reply goes out as chat.postMessage with thread_ts (Slack), or a reply activity to
the asker's message through the Bot Connector (Teams). The bot posts nothing else: no channel messages of its own,
no edits, no reactions. Signing secrets and bot credentials come from env vars only; the database stores at most
an env var *name* per workspace.

The answer: fixed rules (and, only when they find no single machine, the model) pick the machine on the
channel's line and the fault code; the troubleshoot assistant (brief 73) answers from the machine's manuals,
fault table and work orders; ``ai.features.chat_answer`` keeps only cited lines and never says a part is
compatible or safe to install. Read-only toward PLCs, MES and every CMMS.
"""
from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Literal, Optional, Protocol
from uuid import UUID, uuid4

from ai.core import switch as ai_switch
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..core.rate_limit import InMemoryTokenBucket
from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["chat"])
log = logging.getLogger("api.chat")

SLACK_MAX_SKEW = 300
MAX_BODY = 256 * 1024
BOTFRAMEWORK_ISSUER = "https://api.botframework.com"
BOTFRAMEWORK_KEYS = "https://login.botframework.com/v1/.well-known/keys"
SLACK_API = "https://slack.com/api"
# Bot Connector hosts a Teams activity may name as its serviceUrl (anything else is never called).
_SERVICE_HOSTS = re.compile(r"^(smba\.trafficmanager\.net|[a-z0-9.-]+\.botframework\.com|"
                            r"smba\.infra\.(gcc|gov)\.teams\.microsoft\.(com|us))$")


class ChatSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    SLACK_SIGNING_SECRET: str = ""      # Slack app > Basic Information > Signing Secret
    SLACK_BOT_TOKEN: str = ""           # xoxb-...: the default bot token (a workspace may name its own env var)
    TEAMS_APP_ID: str = ""              # the Azure Bot's Microsoft App ID (JWT audience)
    TEAMS_APP_PASSWORD: str = ""        # its client secret (to get a Bot Connector token for replies)
    TEAMS_APP_TENANT: str = "botframework.com"   # the bot's own Entra tenant for single-tenant bots
    CHAT_WEB_BASE_URL: str = ""         # the web app's origin, for "Open in Racklore" links
    CHAT_ASKS_PER_MIN: int = 20         # questions answered per workspace per minute
    CHAT_ANSWER_QUEUE: bool = False     # brief 137: answer in the worker (chat_answer job) instead of in the API


@lru_cache(maxsize=1)
def get_chat_settings() -> ChatSettings:
    return ChatSettings()


@lru_cache(maxsize=1)
def _bucket() -> InMemoryTokenBucket:
    return InMemoryTokenBucket(max_keys=10_000)


def _repo() -> Any:
    return importlib.import_module("store.embed_tokens")


# ---- request verification -------------------------------------------------------------------

def slack_signature(secret: str, timestamp: str, body: bytes) -> str:
    base = b"v0:" + timestamp.encode("ascii") + b":" + body
    return "v0=" + hmac.new(secret.encode("utf-8"), base, hashlib.sha256).hexdigest()


def verify_slack(secret: str, timestamp: Optional[str], signature: Optional[str], body: bytes,
                 *, now: Optional[float] = None) -> bool:
    """Slack's documented check: HMAC-SHA256 of v0:<timestamp>:<body>, and a timestamp within 5 minutes."""
    if not secret or not timestamp or not signature or not timestamp.isdigit():
        return False
    if abs((now if now is not None else time.time()) - int(timestamp)) > SLACK_MAX_SKEW:
        return False
    return hmac.compare_digest(slack_signature(secret, timestamp, body), signature)


KeyResolver = Callable[[str], Any]


def _default_keys(token: str) -> Any:
    return _jwks_client().get_signing_key_from_jwt(token).key


@lru_cache(maxsize=1)
def _jwks_client() -> Any:
    import jwt

    return jwt.PyJWKClient(BOTFRAMEWORK_KEYS, cache_keys=True, lifespan=86400)


def get_teams_keys() -> KeyResolver:
    """Overridable in tests: token -> the Bot Framework public key that signed it."""
    return _default_keys


def verify_teams(authorization: Optional[str], activity: dict[str, Any], *, app_id: str,
                 keys: KeyResolver) -> bool:
    """Bot Framework's documented check for a channel -> bot request."""
    import jwt

    if not app_id or not authorization or not authorization.startswith("Bearer "):
        return False
    token = authorization[len("Bearer "):].strip()
    try:
        claims = jwt.decode(token, keys(token), algorithms=["RS256"], audience=app_id, issuer=BOTFRAMEWORK_ISSUER,
                            leeway=300, options={"require": ["exp", "iss", "aud"]})
    except Exception:  # noqa: BLE001 - any decode / key failure is "not verified"
        return False
    return bool(claims.get("serviceUrl")) and claims.get("serviceUrl") == activity.get("serviceUrl")


def safe_service_url(url: Any) -> Optional[str]:
    if not isinstance(url, str):
        return None
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or not _SERVICE_HOSTS.fullmatch((u.hostname or "").lower()):
        return None
    return url if url.endswith("/") else url + "/"


# ---- sending replies (overridable in tests) -------------------------------------------------

class ChatSender(Protocol):
    def slack_user_name(self, bot_token: str, user_id: str) -> Optional[str]: ...
    def slack_reply(self, bot_token: str, channel: str, thread_ts: str, text: str) -> Optional[str]: ...
    def teams_reply(self, service_url: str, conversation_id: str, reply_to_id: str, text: str) -> Optional[str]: ...


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float = 10.0) -> dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https hosts only
        raw = resp.read(MAX_BODY)
    return json.loads(raw or b"{}")


class HttpChatSender:
    """The platforms' documented methods only: Slack users.info + chat.postMessage (thread_ts), and a Bot
    Connector reply activity (POST /v3/conversations/{id}/activities/{replyToId})."""

    def __init__(self, settings: ChatSettings):
        self.settings = settings
        self._teams_token: tuple[str, float] | None = None

    def slack_user_name(self, bot_token: str, user_id: str) -> Optional[str]:
        url = f"{SLACK_API}/users.info?" + urllib.parse.urlencode({"user": user_id})
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {bot_token}"})
        with urllib.request.urlopen(req, timeout=5.0) as resp:  # noqa: S310 - slack.com only
            d = json.loads(resp.read(MAX_BODY) or b"{}")
        prof = (d.get("user") or {}).get("profile") or {}
        return prof.get("display_name") or prof.get("real_name") or None

    def slack_reply(self, bot_token: str, channel: str, thread_ts: str, text: str) -> Optional[str]:
        d = _post_json(f"{SLACK_API}/chat.postMessage",
                       {"channel": channel, "thread_ts": thread_ts, "text": text, "unfurl_links": False,
                        "unfurl_media": False}, {"Authorization": f"Bearer {bot_token}"})
        if not d.get("ok"):
            raise RuntimeError(f"slack chat.postMessage: {str(d.get('error'))[:60]}")
        return d.get("ts")

    def _connector_token(self) -> str:
        if self._teams_token and self._teams_token[1] > time.time() + 60:
            return self._teams_token[0]
        s = self.settings
        url = f"https://login.microsoftonline.com/{urllib.parse.quote(s.TEAMS_APP_TENANT)}/oauth2/v2.0/token"
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": s.TEAMS_APP_ID,
                                       "client_secret": s.TEAMS_APP_PASSWORD,
                                       "scope": "https://api.botframework.com/.default"}).encode()
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=10.0) as resp:  # noqa: S310 - Microsoft identity only
            d = json.loads(resp.read(MAX_BODY) or b"{}")
        self._teams_token = (d["access_token"], time.time() + float(d.get("expires_in", 3600)))
        return self._teams_token[0]

    def teams_reply(self, service_url: str, conversation_id: str, reply_to_id: str, text: str) -> Optional[str]:
        url = (f"{service_url}v3/conversations/{urllib.parse.quote(conversation_id, safe='')}/activities/"
               f"{urllib.parse.quote(reply_to_id, safe='')}")
        d = _post_json(url, {"type": "message", "text": text, "textFormat": "markdown", "replyToId": reply_to_id},
                       {"Authorization": f"Bearer {self._connector_token()}"})
        return d.get("id")


@lru_cache(maxsize=1)
def _http_sender() -> HttpChatSender:
    return HttpChatSender(get_chat_settings())


def get_chat_sender() -> ChatSender:
    """Overridable in tests (recorded payloads, no network)."""
    return _http_sender()


# ---- the answer backend (overridable in tests) ----------------------------------------------

class ChatBackend(Protocol):
    def find_install(self, platform: str, workspace_id: str) -> Any: ...
    def begin(self, grant: Any, *, event_id: str, channel_id: str, question: str, asked_by: Optional[str],
              line_id: Optional[UUID]) -> tuple[Optional[UUID], list[Any]]: ...
    def answer(self, grant: Any, machine_id: UUID, *, question: str, fault_code: Optional[str]) -> dict[str, Any]: ...
    def finish(self, grant: Any, log_id: UUID, **kw: Any) -> None: ...


class DbChatBackend:
    """Install lookup as the service role; everything else under RLS as the person who installed the bot."""

    def __init__(self, llm: Any = None):
        self.llm = llm

    def find_install(self, platform: str, workspace_id: str) -> Any:
        from store import service_session

        with service_session(get_engine()) as s:
            return _repo().find_install(s, platform, workspace_id)

    def _session(self, grant: Any):
        from store import tenant_session

        return tenant_session(get_engine(), grant.tenant_id, grant.user_id)

    def begin(self, grant: Any, *, event_id: str, channel_id: str, question: str, asked_by: Optional[str],
              line_id: Optional[UUID]) -> tuple[Optional[UUID], list[Any]]:
        import store.machines as machines
        from ai.features.chat_answer import MachineOption
        from store import StoreNotFound

        with self._session(grant) as s:
            if line_id is not None:
                try:
                    import store.lines as lines

                    lines.get(s, line_id)
                except StoreNotFound:
                    line_id = None                  # the mapped line is gone: treat as unmapped
            rec = _repo().record_ask(s, grant.install_id, event_id=event_id, channel_id=channel_id,
                                     question=question, asked_by=asked_by, line_id=line_id)
            if rec is None:
                return None, []
            opts = [] if line_id is None else [MachineOption(str(m.id), m.name)
                                               for m in machines.list(s, line_id, limit=200).items]
            return rec.id, opts

    def answer(self, grant: Any, machine_id: UUID, *, question: str, fault_code: Optional[str]) -> dict[str, Any]:
        from ai.features.troubleshoot import answer_dict, screen_question, troubleshoot

        from .troubleshoot import load_context

        if screen_question(" ".join(x for x in (question, fault_code) if x)).refused:
            return answer_dict(troubleshoot(None, None, question=question, fault_code=fault_code))
        with self._session(grant) as s:
            ctx = load_context(s, machine_id, str(grant.tenant_id))
            ctx = _with_line_main(s, ctx, machine_id)
        a = troubleshoot(None if ai_switch.is_off() else self.llm, ctx, question=question, fault_code=fault_code)
        _log_usage(grant.tenant_id, "troubleshoot", a.model, a.usage)
        return answer_dict(a)

    def finish(self, grant: Any, log_id: UUID, **kw: Any) -> None:
        with self._session(grant) as s:
            _repo().finish_ask(s, log_id, **kw)


def _with_line_main(s: Any, ctx: Any, machine_id: UUID) -> Any:
    """Brief 128: the line's official knowledge first. Line main only, never a draft: the bot answers a channel, and
    it can't tell which person is asking. Best effort like every context section: no line main means no source."""
    from dataclasses import replace

    from .line_members import line_sources_for_machine

    try:
        return replace(ctx, line_sources=line_sources_for_machine(s, machine_id, include_drafts=False))
    except Exception as exc:  # noqa: BLE001 - one missing section never fails the answer
        log.warning("chat_line_main_unavailable", extra={"error_class": type(exc).__name__})
        return ctx


def _log_usage(tenant_id: Any, feature: str, model: Optional[str], usage: Any) -> None:
    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        import store

        with store.service_session(get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=tenant_id, feature=feature, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=0, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the answer
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


def get_chat_llm() -> Any:
    from .troubleshoot import get_troubleshoot_llm

    return get_troubleshoot_llm()


def get_chat_backend(llm: Any = Depends(get_chat_llm)) -> ChatBackend:
    """Overridable in tests."""
    return DbChatBackend(llm)


# ---- the pipeline ---------------------------------------------------------------------------

@dataclass
class Incoming:
    platform: Literal["slack", "teams"]
    workspace_id: str
    channel_id: str
    event_id: str
    text: str
    asked_by: Optional[str]
    deliver: Callable[[str], Optional[str]]          # markdown text -> the platform's id of the reply
    flavor: str = "markdown"


UNMAPPED = ("This channel is not linked to a line in Racklore yet. An admin can link it under "
            "Where techs work > Teams and Slack.")
NO_MACHINE = "Which machine? Name it as it is in Racklore, for example \"F214 on Robot 4\"."


def _link(machine_id: str, code: Optional[str]) -> Optional[str]:
    base = get_chat_settings().CHAT_WEB_BASE_URL.rstrip("/")
    if not base:
        return None
    q = f"?{urllib.parse.urlencode({'fault': code})}" if code else ""
    return f"{base}/machines/{machine_id}{q}"


def handle(msg: Incoming, backend: ChatBackend, llm: Any) -> Optional[str]:
    """One question -> at most one threaded reply. Returns the log status (None: ignored)."""
    from ai.features.chat_answer import compose_reply, reply_markdown, understand

    grant = backend.find_install(msg.platform, msg.workspace_id)
    if grant is None:
        log.info("chat_ignored", extra={"reason": "no_install", "platform": msg.platform})
        return None
    per_min = get_chat_settings().CHAT_ASKS_PER_MIN
    if per_min > 0:
        ok, _ = _bucket().take(f"chat:{grant.install_id}", per_min, per_min / 60.0)
        if not ok:
            log.warning("chat_rate_limited", extra={"platform": msg.platform})
            return None
    ai_switch.set_company(grant.tenant_id)          # brief 321
    if ai_switch.is_off():
        llm = None                                  # the rules pick the machine and the data answers
    line_id = _repo().line_for_channel(grant, msg.channel_id)
    log_id, machines = backend.begin(grant, event_id=msg.event_id, channel_id=msg.channel_id, question=msg.text,
                                     asked_by=msg.asked_by, line_id=line_id)
    if log_id is None:
        return None                                  # a retry of a question already answered
    status, kw = "failed", {}
    try:
        if line_id is None or not machines:
            status = "unmapped"
            ref = msg.deliver(UNMAPPED)
            kw = {"answer": {"text": UNMAPPED}, "reply_ref": ref}
        else:
            ask = understand(llm, msg.text, machines)
            if ask.usage.input_tokens or ask.usage.output_tokens:
                _log_usage(grant.tenant_id, "chat_answer", ask.model, ask.usage)
            if ask.status != "ok":
                names = ", ".join(c.name for c in ask.candidates[:8])
                text = NO_MACHINE + (f" On this line: {names}." if names else "")
                status = "ambiguous"
                ref = msg.deliver(text)
                kw = {"answer": {"text": text}, "reply_ref": ref, "fault_code": ask.fault_code}
            else:
                ans = backend.answer(grant, UUID(ask.machine_id), question=ask.text, fault_code=ask.fault_code)
                reply = compose_reply(ans, machine_name=ask.machine_name or "", link=_link(ask.machine_id,
                                                                                          ask.fault_code))
                text = reply_markdown(reply, flavor=msg.flavor)
                status = reply.status
                answer_id = uuid4()
                ref = msg.deliver(text)
                kw = {"answer": reply.as_dict(), "answer_id": answer_id, "reply_ref": ref,
                      "machine_id": UUID(ask.machine_id), "fault_code": ask.fault_code}
    except Exception as exc:  # noqa: BLE001 - a failed answer is logged, never retried into a second reply
        log.warning("chat_answer_failed", extra={"error_class": type(exc).__name__, "platform": msg.platform})
        status = "failed"
    backend.finish(grant, log_id, status=status, **kw)
    log.info("chat_answered", extra={"platform": msg.platform, "status": status})
    return status


# ---- the chat_answer job (brief 137) ---------------------------------------------------------

CHAT_JOB_KIND = "chat_answer"


def _queue_on() -> bool:
    import jobqueue.client as jc

    return bool(get_chat_settings().CHAT_ANSWER_QUEUE) and CHAT_JOB_KIND in jc.KINDS


def _allowed(grant: Any, platform: str) -> bool:
    per_min = get_chat_settings().CHAT_ASKS_PER_MIN
    if per_min <= 0:
        return True
    ok, _ = _bucket().take(f"chat:{grant.install_id}", per_min, per_min / 60.0)
    if not ok:
        log.warning("chat_rate_limited", extra={"platform": platform})
    return ok


def enqueue_answer(backend: ChatBackend, *, platform: str, workspace_id: str, channel_id: str, event_id: str,
                   text: str, asked_by: Optional[str], reply: dict[str, str], flavor: str) -> Optional[bool]:
    """Hand the question to the worker. True: queued (or a retry of a queued event). False: ignored here (unknown
    workspace or rate limited). None: the queue is off or refused, so the caller answers inline. Secrets never ride
    the queue: the worker reads its own bot token and app password from its own env."""
    if not _queue_on():
        return None
    from jobqueue import submit

    from ..core import get_request_id

    grant = backend.find_install(platform, workspace_id)
    if grant is None:
        log.info("chat_ignored", extra={"reason": "no_install", "platform": platform})
        return False
    if not _allowed(grant, platform):
        return False
    params = {"platform": platform, "workspace_id": workspace_id, "channel_id": channel_id, "event_id": event_id,
              "text": text[:4000], "asked_by": asked_by, "reply": reply, "flavor": flavor}
    try:
        submit(CHAT_JOB_KIND, params, request_id=get_request_id() or "", tenant_id=str(grant.tenant_id),
               idempotency_key=f"chat:{platform}:{workspace_id}:{event_id}"[:200])
    except Exception as exc:  # noqa: BLE001 - broker down: answer here instead of not at all
        log.warning("chat_enqueue_failed", extra={"error_class": type(exc).__name__, "platform": platform})
        return None
    log.info("chat_queued", extra={"platform": platform})
    return True


# ---- platform endpoints ---------------------------------------------------------------------

def _slack_token(grant: Any) -> str:
    ref = getattr(grant, "secret_ref", None)
    if ref and ref.startswith("env:"):
        return os.environ.get(ref[4:], "")
    return get_chat_settings().SLACK_BOT_TOKEN


@router.post("/chat/slack/events")
async def slack_events(request: Request, background: BackgroundTasks,
                       x_slack_request_timestamp: Optional[str] = Header(default=None),
                       x_slack_signature: Optional[str] = Header(default=None),
                       backend: ChatBackend = Depends(get_chat_backend), sender: ChatSender = Depends(get_chat_sender),
                       llm: Any = Depends(get_chat_llm)) -> dict[str, Any]:
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(413, "Too large")
    if not verify_slack(get_chat_settings().SLACK_SIGNING_SECRET, x_slack_request_timestamp, x_slack_signature, body):
        raise HTTPException(401, "Slack signature not valid")
    try:
        d = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Body is not JSON") from None
    if d.get("type") == "url_verification":
        return {"challenge": str(d.get("challenge", ""))[:200]}
    ev = d.get("event") or {}
    if d.get("type") != "event_callback" or ev.get("type") != "app_mention" or ev.get("bot_id") or ev.get("subtype"):
        return {"ok": True}                          # only a person @mentioning the bot is answered
    team, channel, ts = str(d.get("team_id") or ""), str(ev.get("channel") or ""), str(ev.get("ts") or "")
    thread = str(ev.get("thread_ts") or ts)
    user = str(ev.get("user") or "")
    event_id = str(d.get("event_id") or ts)
    if enqueue_answer(backend, platform="slack", workspace_id=team, channel_id=channel, event_id=event_id,
                      text=str(ev.get("text") or ""), asked_by=None,
                      reply={"channel": channel, "thread_ts": thread, "user": user}, flavor="slack") is not None:
        return {"ok": True}

    def run() -> None:
        grant = backend.find_install("slack", team)
        token = _slack_token(grant) if grant is not None else ""
        name = None
        if token and user:
            try:
                name = sender.slack_user_name(token, user)
            except Exception as exc:  # noqa: BLE001 - no name: the log keeps none
                log.warning("slack_user_name_failed", extra={"error_class": type(exc).__name__})

        def deliver(text: str) -> Optional[str]:
            if not token:
                raise RuntimeError("no Slack bot token configured")
            return sender.slack_reply(token, channel, thread, text)

        handle(Incoming("slack", team, channel, event_id, str(ev.get("text") or ""), name,
                        deliver, flavor="slack"), backend, llm)

    background.add_task(run)
    return {"ok": True}


@router.post("/chat/teams/messages")
async def teams_messages(request: Request, background: BackgroundTasks,
                         authorization: Optional[str] = Header(default=None),
                         backend: ChatBackend = Depends(get_chat_backend), sender: ChatSender = Depends(get_chat_sender),
                         llm: Any = Depends(get_chat_llm), keys: KeyResolver = Depends(get_teams_keys)) -> dict[str, Any]:
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(413, "Too large")
    try:
        act = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Body is not JSON") from None
    if not isinstance(act, dict) or not verify_teams(authorization, act, app_id=get_chat_settings().TEAMS_APP_ID,
                                                     keys=keys):
        raise HTTPException(401, "Bot Framework token not valid")
    if act.get("type") != "message" or act.get("channelId") != "msteams":
        return {"ok": True}                          # install / conversationUpdate: nothing to say
    cd = act.get("channelData") or {}
    tenant = str((cd.get("tenant") or {}).get("id") or (act.get("conversation") or {}).get("tenantId") or "")
    channel = str((cd.get("channel") or {}).get("id") or cd.get("teamsChannelId") or "")
    service = safe_service_url(act.get("serviceUrl"))
    conv = str((act.get("conversation") or {}).get("id") or "")
    act_id = str(act.get("id") or "")
    if not (tenant and channel and service and conv and act_id):
        return {"ok": True}                          # a 1:1 or group chat: the bot answers in line channels only
    name = str((act.get("from") or {}).get("name") or "")[:200] or None
    if enqueue_answer(backend, platform="teams", workspace_id=tenant, channel_id=channel, event_id=act_id,
                      text=str(act.get("text") or ""), asked_by=name,
                      reply={"service_url": service, "conversation_id": conv, "reply_to_id": act_id},
                      flavor="markdown") is not None:
        return {"ok": True}

    def run() -> None:
        handle(Incoming("teams", tenant, channel, act_id, str(act.get("text") or ""), name,
                        lambda text: sender.teams_reply(service, conv, act_id, text)), backend, llm)

    background.add_task(run)
    return {"ok": True}


# ---- engineer routes (JWT) ------------------------------------------------------------------

class InstallIn(BaseModel):
    platform: Literal["teams", "slack"]
    workspace_id: str = Field(min_length=1, max_length=100,
                              description="Slack team id (T...) or Microsoft Entra tenant id")
    workspace_name: Optional[str] = Field(None, max_length=200)
    secret_ref: Optional[str] = Field(None, max_length=120,
                                      description="Slack only: env:CHAT_<NAME> holding this workspace's bot token")


class ChatChannelIn(BaseModel):
    channel_id: str = Field(min_length=1, max_length=200)
    line_id: UUID
    name: Optional[str] = Field(None, max_length=200, description="e.g. #line-4")


class InstallStatusIn(BaseModel):
    status: Literal["active", "disabled"]


class ChatChannelOut(BaseModel):
    channel_id: str
    line_id: str
    name: Optional[str] = None


class InstallOut(BaseModel):
    id: str
    platform: Literal["teams", "slack"]
    workspace_id: str
    workspace_name: Optional[str] = None
    status: Literal["active", "disabled"]
    secret_ref: Optional[str] = None
    channels: list[ChatChannelOut]
    created_at: Any = None


class InstallList(BaseModel):
    items: list[InstallOut]


class ChatLogOut(BaseModel):
    id: str
    channel_id: str
    line_id: Optional[str] = None
    machine_id: Optional[str] = None
    fault_code: Optional[str] = None
    question: str
    asked_by: Optional[str] = None
    status: str
    answer_id: Optional[str] = None
    answer: dict[str, Any]
    created_at: Any = None
    answered_at: Any = None


class ChatLogPage(BaseModel):
    items: list[ChatLogOut]
    next_cursor: Optional[str] = None


def _s(v: Any) -> Optional[str]:
    return None if v is None else str(v)


def install_out(i: Any) -> InstallOut:
    return InstallOut(id=str(i.id), platform=i.platform, workspace_id=i.workspace_id, workspace_name=i.workspace_name,
                      status=i.status, secret_ref=i.secret_ref, created_at=i.created_at,
                      channels=[ChatChannelOut(channel_id=k, line_id=str(v.get("line_id")), name=v.get("name"))
                                for k, v in sorted(i.channel_lines.items())])


def log_out(x: Any) -> ChatLogOut:
    return ChatLogOut(id=str(x.id), channel_id=x.channel_id, line_id=_s(x.line_id), machine_id=_s(x.machine_id),
                      fault_code=x.fault_code, question=x.question, asked_by=x.asked_by, status=x.status,
                      answer_id=_s(x.answer_id), answer=x.answer, created_at=x.created_at, answered_at=x.answered_at)


@router.post("/chat/installs", response_model=InstallOut, status_code=201)
def create_install(body: InstallIn, principal=Depends(require("plant:write"))) -> InstallOut:
    with tenant_db(principal) as s:
        return install_out(_repo().create_install(s, platform=body.platform, workspace_id=body.workspace_id,
                                                  workspace_name=body.workspace_name, secret_ref=body.secret_ref))


@router.get("/chat/installs", response_model=InstallList)
def list_installs(principal=Depends(require("plant:read"))) -> InstallList:
    with tenant_db(principal) as s:
        return InstallList(items=[install_out(i) for i in _repo().list_installs(s)])


@router.post("/chat/installs/{install_id}/channels", response_model=InstallOut)
def map_channel(install_id: UUID, body: ChatChannelIn, principal=Depends(require("plant:write"))) -> InstallOut:
    with tenant_db(principal) as s:
        return install_out(_repo().map_channel(s, install_id, body.channel_id, body.line_id, name=body.name))


@router.delete("/chat/installs/{install_id}/channels", response_model=InstallOut)
def unmap_channel(install_id: UUID, channel_id: str = Query(min_length=1, max_length=200),
                  principal=Depends(require("plant:write"))) -> InstallOut:
    with tenant_db(principal) as s:
        return install_out(_repo().unmap_channel(s, install_id, channel_id))


@router.post("/chat/installs/{install_id}/status", response_model=InstallOut)
def set_install_status(install_id: UUID, body: InstallStatusIn, principal=Depends(require("plant:write"))) -> InstallOut:
    with tenant_db(principal) as s:
        return install_out(_repo().set_install_status(s, install_id, body.status))


@router.get("/chat/log", response_model=ChatLogPage)
def chat_log(line_id: Optional[UUID] = None, cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
             principal=Depends(require("plant:read"))) -> ChatLogPage:
    with tenant_db(principal) as s:
        page = _repo().list_log(s, line_id=line_id, cursor=cursor, limit=limit)
    return ChatLogPage(items=[log_out(x) for x in page.items], next_cursor=page.next_cursor)


__all__ = ["ChatSettings", "DbChatBackend", "HttpChatSender", "Incoming", "get_chat_backend", "get_chat_llm",
           "get_chat_sender", "get_chat_settings", "get_teams_keys", "handle", "router", "safe_service_url",
           "slack_signature", "verify_slack", "verify_teams"]

# Old names, kept for imports (OpenAPI uses the prefixed names).
ChannelIn = ChatChannelIn
ChannelOut = ChatChannelOut
