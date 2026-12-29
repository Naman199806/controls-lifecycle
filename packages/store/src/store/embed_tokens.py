"""Where techs work (brief 117): embed tokens, chat installs and the chat log.

Embed tokens are view-only credentials for one machine or one line, shown inside a CMMS side panel or work-order
tab, a Teams tab or an HMI browser. Only a SHA-256 of the token is stored; the plaintext is returned once.
A token resolves (service role) to a ``Grant``; the panel is then read under RLS *as the token's creator*, so a
creator who leaves the company takes their tokens with them. Revoked or expired tokens resolve to nothing.

``allowed_origins`` are the https origins that may frame the panel. The web app turns them into a CSP
``frame-ancestors`` header (``frame_ancestors``); the API also refuses a panel request whose declared parent
origin is not on the list (``parent_allowed``).

Chat installs map a Teams tenant or Slack workspace to one company, and each channel to one of its lines.
No secret is stored: ``secret_ref`` names an env var (``env:CHAT_...``) holding a per-workspace bot token.
The chat log keeps each question, what the bot replied and the asker's display name; ``event_id`` makes a
platform retry a no-op.

Chat installs and the chat log live in this module (with the embed tokens) because brief 117 owns this one
store file; they can move to ``store.chat`` later without a schema change.

Read-only toward plant systems and the CMMS: these rows are only ever written to our own database.
"""
from __future__ import annotations

import builtins
import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import urlsplit
from uuid import UUID


from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

TOKEN_PREFIX = "emb_"
TOKEN_RANDOM_CHARS = 40
DISPLAY_PREFIX_LEN = 10
SCOPES = ("machine", "line")
MAX_ORIGINS = 20
MAX_LABEL = 200
MAX_DAYS = 730
DEFAULT_DAYS = 365
MAX_TOKENS_PER_TARGET = 50
TOUCH_INTERVAL_SECONDS = 60

PLATFORMS = ("teams", "slack")
INSTALL_STATUSES = ("active", "disabled")
LOG_STATUSES = ("received", "answered", "not_covered", "refused", "unmapped", "ambiguous", "failed")
MAX_CHANNELS = 200
MAX_QUESTION = 2000
MAX_ASKED_BY = 200
MAX_ANSWER_BYTES = 40_000

_HOST = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")
_LOCAL = {"localhost", "127.0.0.1"}
_SECRET_REF = re.compile(r"^env:CHAT_[A-Z0-9_]{1,100}$")
_CHANNEL = re.compile(r"^[A-Za-z0-9:@._\-]{1,200}$")
_WORKSPACE = re.compile(r"^[A-Za-z0-9:@._\-]{1,100}$")

_T_COLS = ("id, scope, machine_id, line_id, prefix, label, allowed_origins, expires_at, revoked_at, last_used_at, "
           "created_by, created_at")
_I_COLS = "id, platform, workspace_id, workspace_name, channel_lines, status, secret_ref, installed_by, created_at, updated_at"
_L_COLS = ("id, install_id, event_id, channel_id, line_id, machine_id, fault_code, question, asked_by, status, "
           "answer_id, answer, reply_ref, created_at, answered_at")


# ---- types ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class EmbedToken:
    id: UUID
    scope: str
    machine_id: Optional[UUID]
    line_id: Optional[UUID]
    prefix: str
    label: Optional[str]
    allowed_origins: tuple[str, ...]
    expires_at: Optional[datetime]
    revoked_at: Optional[datetime]
    last_used_at: Optional[datetime]
    created_by: Optional[UUID]
    created_at: datetime

    @property
    def revoked(self) -> bool:
        return self.revoked_at is not None

    @property
    def target_id(self) -> UUID:
        return self.machine_id if self.scope == "machine" else self.line_id  # type: ignore[return-value]


@dataclass(frozen=True)
class Grant:
    """What a valid embed token allows: viewing one machine or one line, as the person who made the token."""
    token_id: UUID
    tenant_id: UUID
    user_id: UUID
    scope: str
    machine_id: Optional[UUID]
    line_id: Optional[UUID]
    allowed_origins: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChatInstall:
    id: UUID
    platform: str
    workspace_id: str
    workspace_name: Optional[str]
    channel_lines: dict[str, dict[str, Any]]
    status: str
    secret_ref: Optional[str]
    installed_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class InstallGrant:
    """An active install, as the service role found it from the workspace id an incoming event named."""
    install_id: UUID
    tenant_id: UUID
    user_id: UUID
    platform: str
    workspace_id: str
    channel_lines: dict[str, dict[str, Any]]
    secret_ref: Optional[str]


@dataclass(frozen=True)
class ChatLog:
    id: UUID
    install_id: UUID
    event_id: str
    channel_id: str
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    fault_code: Optional[str]
    question: str
    asked_by: Optional[str]
    status: str
    answer_id: Optional[UUID]
    answer: dict[str, Any] = field(default_factory=dict)
    reply_ref: Optional[str] = None
    created_at: Optional[datetime] = None
    answered_at: Optional[datetime] = None


# ---- pure helpers --------------------------------------------------------------------------------

def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def generate_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(TOKEN_RANDOM_CHARS)[:TOKEN_RANDOM_CHARS]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def normalize_origin(raw: Any) -> str:
    """``https://host[:port]`` (lower case, no path). Plain http only for localhost. No wildcards."""
    v = (raw if isinstance(raw, str) else "").strip()
    if v.endswith("/"):
        v = v[:-1]
    try:
        u = urlsplit(v)
        port = u.port
    except ValueError:
        raise _bad("allowed_origins", f"not an origin: {v[:80]!r}") from None
    host = (u.hostname or "").lower()
    ok = (u.scheme in ("https", "http") and host and _HOST.fullmatch(host) and not u.path and not u.query
          and not u.fragment and not u.username and not u.password and "*" not in v
          and (u.scheme == "https" or host in _LOCAL))
    if not ok:
        raise _bad("allowed_origins", "an allowed origin is https://host[:port] (no path, no wildcard); "
                   f"got {v[:80]!r}")
    return f"{u.scheme}://{host}" + (f":{port}" if port else "")


def clean_origins(origins: Sequence[str] | None) -> list[str]:
    out = list(dict.fromkeys(normalize_origin(o) for o in (origins or ())))
    if len(out) > MAX_ORIGINS:
        raise _bad("allowed_origins", f"at most {MAX_ORIGINS} allowed origins")
    return out


def frame_ancestors(origins: Sequence[str]) -> str:
    """The CSP ``frame-ancestors`` value for a token's origins (each one already clean)."""
    return " ".join(["'self'", *[normalize_origin(o) for o in origins]])


def parent_allowed(grant: Grant, parent: Optional[str], *, self_origin: Optional[str] = None) -> bool:
    """The page declares the origin that frames it (None / "" when opened on its own, e.g. from a QR label)."""
    if not parent:
        return True
    try:
        p = normalize_origin(parent)
    except StoreInvalidInput:
        return False
    if self_origin:
        try:
            if p == normalize_origin(self_origin):
                return True
        except StoreInvalidInput:
            pass
    return p in grant.allowed_origins


def expires_from_days(days: int, *, now: Optional[datetime] = None) -> datetime:
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= MAX_DAYS:
        raise _bad("expires_in_days", f"expires_in_days must be 1 to {MAX_DAYS}")
    return (now or datetime.now(timezone.utc)) + timedelta(days=days)


def clean_secret_ref(v: Optional[str]) -> Optional[str]:
    if v is None or v == "":
        return None
    if not _SECRET_REF.fullmatch(v):
        raise _bad("secret_ref", "secret_ref must name an env var: env:CHAT_<NAME> (never the token itself)")
    return v


def line_for_channel(install: InstallGrant | ChatInstall, channel_id: str) -> Optional[UUID]:
    entry = install.channel_lines.get(channel_id)
    if not isinstance(entry, Mapping):
        return None
    try:
        return UUID(str(entry.get("line_id")))
    except ValueError:
        return None


def _text(v: Optional[str], name: str, limit: int) -> Optional[str]:
    v = (v or "").strip() or None
    if v is not None and len(v) > limit:
        raise _bad(name, f"{name} must be at most {limit} characters")
    return v


def _json(v: Any, default: Any) -> Any:
    if v is None:
        return default
    return json.loads(v) if isinstance(v, str) else v


# ---- embed tokens --------------------------------------------------------------------------------

def _token(r: Any) -> EmbedToken:
    return EmbedToken(id=r.id, scope=r.scope, machine_id=r.machine_id, line_id=r.line_id, prefix=r.prefix,
                      label=r.label, allowed_origins=tuple(r.allowed_origins or ()), expires_at=r.expires_at,
                      revoked_at=r.revoked_at, last_used_at=r.last_used_at, created_by=r.created_by,
                      created_at=r.created_at)


def create(s: TenantSession, *, scope: str, target_id: UUID, allowed_origins: Sequence[str] = (),
           label: Optional[str] = None, expires_at: Optional[datetime] = None) -> tuple[EmbedToken, str]:
    """A view-only token for one machine or line. Returns (record, plaintext): show the plaintext once."""
    if scope not in SCOPES:
        raise _bad("scope", "scope must be machine or line")
    origins = clean_origins(allowed_origins)
    label = _text(label, "label", MAX_LABEL)
    if expires_at is not None and expires_at.tzinfo is None:
        raise _bad("expires_at", "expires_at needs a time zone")
    col = "machine_id" if scope == "machine" else "line_id"
    require_visible(s, scope, target_id)
    live = one_or_none(s, f"select count(*) as n from embed_token where {col} = :t and revoked_at is null",
                       t=target_id)
    if live.n >= MAX_TOKENS_PER_TARGET:
        raise _bad("target_id", f"a {scope} can have at most {MAX_TOKENS_PER_TARGET} active embed tokens")
    token = generate_token()
    r = one_or_none(s, f"insert into embed_token (id, tenant_id, scope, {col}, token_hash, prefix, label, "
                       "allowed_origins, expires_at, created_by) values (:id, :t, :sc, :tg, :h, :p, :l, :o, :e, :u) "
                       f"returning {_T_COLS}",
                    id=uuid7(), t=s.tenant_id, sc=scope, tg=target_id, h=hash_token(token),
                    p=token[:DISPLAY_PREFIX_LEN], l=label, o=origins, e=expires_at, u=s.user_id)
    return _token(r), token


def list_tokens(s: TenantSession, *, machine_id: Optional[UUID] = None,
                line_id: Optional[UUID] = None) -> builtins.list[EmbedToken]:
    where, params = [], {}
    if machine_id is not None:
        where.append("machine_id = :m")
        params["m"] = machine_id
    if line_id is not None:
        where.append("line_id = :l")
        params["l"] = line_id
    sql = f"select {_T_COLS} from embed_token" + (" where " + " and ".join(where) if where else "")
    return [_token(r) for r in rows(s, sql + " order by id desc limit 500", **params)]


def get_token(s: TenantSession, token_id: UUID) -> EmbedToken:
    r = one_or_none(s, f"select {_T_COLS} from embed_token where id = :id", id=token_id)
    if r is None:
        raise StoreNotFound(f"embed_token {token_id} not found", details={"table": "embed_token", "id": str(token_id)})
    return _token(r)


def revoke(s: TenantSession, token_id: UUID) -> EmbedToken:
    """Idempotent: revoking a revoked token keeps the first revoked_at."""
    r = one_or_none(s, "update embed_token set revoked_at = coalesce(revoked_at, now()) where id = :id "
                       f"returning {_T_COLS}", id=token_id)
    if r is None:
        raise StoreNotFound(f"embed_token {token_id} not found", details={"table": "embed_token", "id": str(token_id)})
    return _token(r)


def resolve(s: ServiceSession, token: str) -> Optional[Grant]:
    """Service role: the grant for a valid, unrevoked, unexpired token whose creator still exists, else None."""
    if not token or not isinstance(token, str) or not token.startswith(TOKEN_PREFIX) or len(token) > 100:
        return None
    r = one_or_none(s, "select id, tenant_id, scope, machine_id, line_id, allowed_origins, created_by, revoked_at, "
                       "(expires_at is not null and expires_at <= now()) as expired from embed_token "
                       "where token_hash = :h", h=hash_token(token))
    if r is None or r.revoked_at is not None or r.expired or r.created_by is None:
        return None
    member = one_or_none(s, "select 1 from tenant_member where tenant_id = :t and user_id = :u",
                         t=r.tenant_id, u=r.created_by)
    if member is None:
        return None
    execute(s, "update embed_token set last_used_at = now() where id = :id and "
               "(last_used_at is null or last_used_at < now() - make_interval(secs => :iv))",
            id=r.id, iv=TOUCH_INTERVAL_SECONDS)
    return Grant(token_id=r.id, tenant_id=r.tenant_id, user_id=r.created_by, scope=r.scope, machine_id=r.machine_id,
                 line_id=r.line_id, allowed_origins=tuple(r.allowed_origins or ()))


def in_scope(s: TenantSession, grant: Grant, machine_id: UUID) -> bool:
    """May this grant show this machine? A machine token: that machine. A line token: any machine on the line."""
    if grant.scope == "machine":
        return grant.machine_id == machine_id
    r = one_or_none(s, "select line_id from machine where id = :id", id=machine_id)
    return r is not None and r.line_id == grant.line_id


def line_in_scope(grant: Grant, line_id: UUID) -> bool:
    return grant.scope == "line" and grant.line_id == line_id


@dataclass(frozen=True)
class BoardMachine:
    id: UUID
    name: str
    open_faults: int
    top_title: Optional[str] = None
    top_code: Optional[str] = None
    top_severity: Optional[int] = None
    top_started_at: Optional[datetime] = None


@dataclass(frozen=True)
class LineBoard:
    line_id: UUID
    line_name: str
    plant_name: str
    machines: tuple[BoardMachine, ...]


MAX_BOARD_MACHINES = 200


def line_board(s: TenantSession, line_id: UUID) -> LineBoard:
    """A line's machines with their open faults (count and the most severe one), down machines first."""
    ln = one_or_none(s, "select l.id, l.name, p.name as plant_name from line l join plant p on p.id = l.plant_id "
                        "where l.id = :l", l=line_id)
    if ln is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
    got = rows(s, """
        select m.id, m.name, coalesce(f.n, 0) as n, t.title, t.fault_code, t.severity, t.started_at
        from machine m
        left join lateral (select count(*) as n from incident i
                           where i.machine_id = m.id and i.status in ('open', 'monitoring')) f on true
        left join lateral (select title, fault_code, severity, started_at from incident i
                           where i.machine_id = m.id and i.status in ('open', 'monitoring')
                           order by severity, started_at desc, id limit 1) t on true
        where m.line_id = :l
        order by (coalesce(f.n, 0) = 0), t.severity nulls last, m.name, m.id
        limit :n""", l=line_id, n=MAX_BOARD_MACHINES)
    return LineBoard(line_id=ln.id, line_name=ln.name, plant_name=ln.plant_name, machines=tuple(
        BoardMachine(id=r.id, name=r.name, open_faults=int(r.n), top_title=r.title, top_code=r.fault_code,
                     top_severity=r.severity, top_started_at=r.started_at) for r in got))


# ---- chat installs -------------------------------------------------------------------------------

def _install(r: Any) -> ChatInstall:
    return ChatInstall(id=r.id, platform=r.platform, workspace_id=r.workspace_id, workspace_name=r.workspace_name,
                       channel_lines=_json(r.channel_lines, {}), status=r.status, secret_ref=r.secret_ref,
                       installed_by=r.installed_by, created_at=r.created_at, updated_at=r.updated_at)


def create_install(s: TenantSession, *, platform: str, workspace_id: str, workspace_name: Optional[str] = None,
                   secret_ref: Optional[str] = None) -> ChatInstall:
    if platform not in PLATFORMS:
        raise _bad("platform", "platform must be teams or slack")
    ws = (workspace_id or "").strip()
    if not _WORKSPACE.fullmatch(ws):
        raise _bad("workspace_id", "workspace_id is the Slack team id (T...) or the Microsoft tenant id")
    name = _text(workspace_name, "workspace_name", 200)
    ref = clean_secret_ref(secret_ref)
    # Brief 371: the answer never depends on another company. Connecting the same workspace again keeps the one
    # install and takes a newer name or secret; which company receives its messages is decided in find_install.
    r = one_or_none(s, "insert into chat_install as c (id, tenant_id, platform, workspace_id, workspace_name, "
                       "secret_ref, installed_by) values (:id, :t, :p, :w, :n, :r, :u) "
                       "on conflict (tenant_id, platform, workspace_id) do update set "
                       "workspace_name = coalesce(excluded.workspace_name, c.workspace_name), "
                       "secret_ref = coalesce(excluded.secret_ref, c.secret_ref), updated_at = now() "
                       f"returning {_I_COLS}",
                    id=uuid7(), t=s.tenant_id, p=platform, w=ws, n=name, r=ref, u=s.user_id)
    return _install(r)


def list_installs(s: TenantSession) -> builtins.list[ChatInstall]:
    return [_install(r) for r in rows(s, f"select {_I_COLS} from chat_install order by id limit 100")]


def get_install(s: TenantSession, install_id: UUID) -> ChatInstall:
    r = one_or_none(s, f"select {_I_COLS} from chat_install where id = :id", id=install_id)
    if r is None:
        raise StoreNotFound(f"chat_install {install_id} not found",
                            details={"table": "chat_install", "id": str(install_id)})
    return _install(r)


def _save_channels(s: TenantSession, install_id: UUID, channels: dict[str, Any]) -> ChatInstall:
    r = one_or_none(s, "update chat_install set channel_lines = cast(:c as jsonb), updated_at = now() where id = :id "
                       f"returning {_I_COLS}", id=install_id, c=json.dumps(channels, sort_keys=True))
    return _install(r)


def map_channel(s: TenantSession, install_id: UUID, channel_id: str, line_id: UUID,
                name: Optional[str] = None) -> ChatInstall:
    """The bot answers in this channel about this line. One line per channel; a line may have many channels."""
    inst = get_install(s, install_id)
    if not _CHANNEL.fullmatch(channel_id or ""):
        raise _bad("channel_id", "channel_id is the platform's channel id (Slack C..., Teams 19:...@thread...)")
    require_visible(s, "line", line_id)
    channels = dict(inst.channel_lines)
    if channel_id not in channels and len(channels) >= MAX_CHANNELS:
        raise _bad("channel_id", f"at most {MAX_CHANNELS} channels per install")
    channels[channel_id] = {"line_id": str(line_id), "name": _text(name, "name", 200)}
    return _save_channels(s, install_id, channels)


def unmap_channel(s: TenantSession, install_id: UUID, channel_id: str) -> ChatInstall:
    inst = get_install(s, install_id)
    channels = {k: v for k, v in inst.channel_lines.items() if k != channel_id}
    return _save_channels(s, install_id, channels)


def set_install_status(s: TenantSession, install_id: UUID, status: str) -> ChatInstall:
    if status not in INSTALL_STATUSES:
        raise _bad("status", "status must be active or disabled")
    r = one_or_none(s, "update chat_install set status = :st, updated_at = now() where id = :id "
                       f"returning {_I_COLS}", id=install_id, st=status)
    if r is None:
        raise StoreNotFound(f"chat_install {install_id} not found",
                            details={"table": "chat_install", "id": str(install_id)})
    return _install(r)


def find_install(s: ServiceSession, platform: str, workspace_id: str) -> Optional[InstallGrant]:
    """Service role: the active install for an incoming event's workspace, else None (the bot stays silent)."""
    if platform not in PLATFORMS or not workspace_id or len(workspace_id) > 100:
        return None
    r = one_or_none(s, "select id, tenant_id, platform, workspace_id, channel_lines, secret_ref, installed_by, status "
                       "from chat_install where platform = :p and workspace_id = :w "
                       "order by created_at, id limit 1", p=platform, w=workspace_id)     # brief 371: the first holds it
    if r is None or r.status != "active" or r.installed_by is None:
        return None
    if one_or_none(s, "select 1 from tenant_member where tenant_id = :t and user_id = :u",
                   t=r.tenant_id, u=r.installed_by) is None:
        return None
    return InstallGrant(install_id=r.id, tenant_id=r.tenant_id, user_id=r.installed_by, platform=r.platform,
                        workspace_id=r.workspace_id, channel_lines=_json(r.channel_lines, {}),
                        secret_ref=r.secret_ref)


# ---- chat log ------------------------------------------------------------------------------------

def _log(r: Any) -> ChatLog:
    return ChatLog(id=r.id, install_id=r.install_id, event_id=r.event_id, channel_id=r.channel_id, line_id=r.line_id,
                   machine_id=r.machine_id, fault_code=r.fault_code, question=r.question, asked_by=r.asked_by,
                   status=r.status, answer_id=r.answer_id, answer=_json(r.answer, {}), reply_ref=r.reply_ref,
                   created_at=r.created_at, answered_at=r.answered_at)


def record_ask(s: TenantSession, install_id: UUID, *, event_id: str, channel_id: str, question: str,
               asked_by: Optional[str], line_id: Optional[UUID] = None) -> Optional[ChatLog]:
    """A question arrived. None when this event was already recorded (a platform retry: answer once)."""
    require_visible(s, "chat_install", install_id)
    q = (question or "").strip()[:MAX_QUESTION] or "(empty)"
    who = (asked_by or "").strip()[:MAX_ASKED_BY] or None
    r = one_or_none(s, "insert into chat_log (id, tenant_id, install_id, event_id, channel_id, line_id, question, "
                       "asked_by) values (:id, :t, :i, :e, :c, :l, :q, :a) "
                       f"on conflict (install_id, event_id) do nothing returning {_L_COLS}",
                    id=uuid7(), t=s.tenant_id, i=install_id, e=(event_id or "")[:200] or "-",
                    c=(channel_id or "")[:200] or "-", l=line_id, q=q, a=who)
    return _log(r) if r is not None else None


def finish_ask(s: TenantSession, log_id: UUID, *, status: str, machine_id: Optional[UUID] = None,
               fault_code: Optional[str] = None, answer: Optional[dict[str, Any]] = None,
               answer_id: Optional[UUID] = None, reply_ref: Optional[str] = None) -> ChatLog:
    if status not in LOG_STATUSES or status == "received":
        raise _bad("status", f"status must be one of {', '.join(LOG_STATUSES[1:])}")
    body = json.dumps(answer or {}, sort_keys=True, default=str)
    if len(body.encode("utf-8")) > MAX_ANSWER_BYTES:
        body = json.dumps({"truncated": True, "text": str((answer or {}).get("text", ""))[:4000]})
    r = one_or_none(s, "update chat_log set status = :st, machine_id = :m, fault_code = :f, answer = cast(:a as jsonb), "
                       "answer_id = :aid, reply_ref = :rr, answered_at = now() where id = :id "
                       f"returning {_L_COLS}",
                    id=log_id, st=status, m=machine_id, f=(fault_code or None) and fault_code[:100], a=body,
                    aid=answer_id, rr=(reply_ref or None) and reply_ref[:200])
    if r is None:
        raise StoreNotFound(f"chat_log {log_id} not found", details={"table": "chat_log", "id": str(log_id)})
    return _log(r)


def list_log(s: TenantSession, *, line_id: Optional[UUID] = None, install_id: Optional[UUID] = None, cursor: Optional[str] = None,
             limit: Optional[int] = None) -> Page[ChatLog]:
    """Newest first, cursor paged."""
    n = clamp_limit(limit)
    key = decode_cursor("chat_log", cursor)
    where, params = [], {"_lim": n + 1}
    if line_id is not None:
        where.append("line_id = :l")
        params["l"] = line_id
    if install_id is not None:
        where.append("install_id = :i")
        params["i"] = install_id
    if key is not None:
        where.append("id < :_before")
        params["_before"] = UUID(key[0])
    sql = f"select {_L_COLS} from chat_log" + (" where " + " and ".join(where) if where else "")
    got = rows(s, sql + " order by id desc limit :_lim", **params)
    items = [_log(r) for r in got[:n]]
    nxt = encode_cursor("chat_log", [got[n - 1].id]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


__all__ = [
    "BoardMachine", "LineBoard", "line_board", "ChatInstall", "ChatLog", "DEFAULT_DAYS", "EmbedToken", "Grant", "InstallGrant", "MAX_DAYS", "MAX_ORIGINS",
    "PLATFORMS", "SCOPES", "TOKEN_PREFIX", "clean_origins", "clean_secret_ref", "create", "create_install",
    "expires_from_days", "find_install", "finish_ask", "frame_ancestors", "generate_token", "get_install",
    "get_token", "hash_token", "in_scope", "line_for_channel", "line_in_scope", "list_installs", "list_log",
    "list_tokens", "map_channel", "normalize_origin", "parent_allowed", "record_ask", "resolve", "revoke",
    "set_install_status", "unmap_channel",
]
