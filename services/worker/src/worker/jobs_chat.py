"""chat_answer: answer a Teams or Slack question in the worker (brief 137, follow-up of brief 117).

The API verifies the platform request, acknowledges it at once and, with ``CHAT_ANSWER_QUEUE=1``, queues this job
(idempotency key = platform + workspace + event, so a platform retry is the same job). Here the same pipeline as the
API's inline path runs, with no webhook clock ticking:

1. the install for the workspace (service role) and the line mapped to the channel; the question is recorded in the
   chat log under RLS as the person who installed the bot (a retried event is recorded once and answered once);
2. fixed rules (and, only when they find no single machine, the model) pick the machine and the fault code
   (``ai.features.chat_answer.understand``);
3. the troubleshoot assistant (brief 73) answers from the machine's line main, fault table, manuals and work orders;
   ``ai.features.chat_answer.compose_reply`` keeps only cited lines and never says a part is compatible or safe to
   install;
4. ONE reply in the asker's thread (Slack chat.postMessage with thread_ts; a Bot Connector reply activity on Teams).

A failure is logged in the chat log as "failed" and never retried into a second reply. Tokens and the Teams app
password come from the worker's own env, never from the job. Read-only toward PLCs, MES and every CMMS.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable, Mapping, Optional, Protocol
from uuid import UUID, uuid4

from worker import logs
from worker.app import app
from worker.jobs import run_job

KIND = "chat_answer"
MAX_TEXT = 4000
MAX_BODY = 256 * 1024
SLACK_API = "https://slack.com/api"
UNMAPPED = ("This channel is not linked to a line in Racklore yet. An admin can link it under "
            "Where techs work > Teams and Slack.")
NO_MACHINE = "Which machine? Name it as it is in Racklore, for example \"F214 on Robot 4\"."
# Bot Connector hosts a Teams activity may name as its serviceUrl (same allow-list as the API).
_SERVICE_HOSTS = re.compile(r"^(smba\.trafficmanager\.net|[a-z0-9.-]+\.botframework\.com|"
                            r"smba\.infra\.(gcc|gov)\.teams\.microsoft\.(com|us))$")
MAX_DEVICES = 200
MAX_MANUALS = 5
MAX_STOCK_ROWS = 2000

log = logging.getLogger("worker.chat_answer")


@dataclass(frozen=True)
class ChatJob:
    platform: str
    workspace_id: str
    channel_id: str
    event_id: str
    text: str
    asked_by: Optional[str] = None
    flavor: str = "markdown"
    reply: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_kwargs(cls, kw: Mapping[str, Any]) -> "ChatJob":
        platform = str(kw.get("platform") or "")
        if platform not in ("slack", "teams"):
            raise ValueError("platform must be slack or teams")
        reply = kw.get("reply") or {}
        return cls(platform=platform, workspace_id=str(kw.get("workspace_id") or "")[:100],
                   channel_id=str(kw.get("channel_id") or "")[:200], event_id=str(kw.get("event_id") or "")[:200],
                   text=str(kw.get("text") or "")[:MAX_TEXT],
                   asked_by=(str(kw["asked_by"])[:200] if kw.get("asked_by") else None),
                   flavor="slack" if kw.get("flavor") == "slack" else "markdown",
                   reply={str(k): str(v) for k, v in reply.items()} if isinstance(reply, Mapping) else {})


class ChatBackend(Protocol):
    def find_install(self, platform: str, workspace_id: str) -> Any: ...
    def begin(self, grant: Any, *, event_id: str, channel_id: str, question: str, asked_by: Optional[str],
              line_id: Optional[UUID]) -> tuple[Optional[UUID], list[Any]]: ...
    def answer(self, grant: Any, machine_id: UUID, *, question: str, fault_code: Optional[str]) -> dict[str, Any]: ...
    def finish(self, grant: Any, log_id: UUID, **kw: Any) -> None: ...


class Replier(Protocol):
    def user_name(self, job: ChatJob, grant: Any) -> Optional[str]: ...
    def send(self, job: ChatJob, grant: Any, text: str) -> Optional[str]: ...


def _line_for_channel(grant: Any, channel_id: str) -> Optional[UUID]:
    entry = (getattr(grant, "channel_lines", None) or {}).get(channel_id)
    if not isinstance(entry, Mapping):
        return None
    try:
        return UUID(str(entry.get("line_id")))
    except ValueError:
        return None


def _link(base: str, machine_id: str, code: Optional[str]) -> Optional[str]:
    base = (base or "").rstrip("/")
    if not base:
        return None
    q = f"?{urllib.parse.urlencode({'fault': code})}" if code else ""
    return f"{base}/machines/{machine_id}{q}"


def answer_chat(job: ChatJob, *, backend: ChatBackend, replier: Replier, llm: Any, link_base: str,
                on_usage: Optional[Callable[[Any, str, Any], None]] = None) -> Optional[str]:
    """One queued question -> at most one threaded reply. Returns the chat log status (None: ignored)."""
    from ai.features.chat_answer import compose_reply, reply_markdown, understand

    grant = backend.find_install(job.platform, job.workspace_id)
    if grant is None:
        log.info("chat_ignored", extra={"fields": {"reason": "no_install", "platform": job.platform}})
        return None
    asked_by = job.asked_by
    if asked_by is None:
        try:
            asked_by = replier.user_name(job, grant)
        except Exception as exc:  # noqa: BLE001 - no name: the log keeps none
            log.warning("chat_user_name_failed", extra={"fields": {"error_class": type(exc).__name__}})
    line_id = _line_for_channel(grant, job.channel_id)
    log_id, machines = backend.begin(grant, event_id=job.event_id, channel_id=job.channel_id, question=job.text,
                                     asked_by=asked_by, line_id=line_id)
    if log_id is None:
        return None                                  # already answered (a retried job or event)
    status, kw = "failed", {}
    try:
        if line_id is None or not machines:
            status = "unmapped"
            kw = {"answer": {"text": UNMAPPED}, "reply_ref": replier.send(job, grant, UNMAPPED)}
        else:
            ask = understand(llm, job.text, machines)
            if on_usage and (ask.usage.input_tokens or ask.usage.output_tokens):
                on_usage(grant, "chat_answer", ask)
            if ask.status != "ok":
                names = ", ".join(c.name for c in ask.candidates[:8])
                text = NO_MACHINE + (f" On this line: {names}." if names else "")
                status = "ambiguous"
                kw = {"answer": {"text": text}, "reply_ref": replier.send(job, grant, text),
                      "fault_code": ask.fault_code}
            else:
                ans = backend.answer(grant, UUID(ask.machine_id), question=ask.text, fault_code=ask.fault_code)
                reply = compose_reply(ans, machine_name=ask.machine_name or "",
                                      link=_link(link_base, ask.machine_id, ask.fault_code))
                text = reply_markdown(reply, flavor=job.flavor)
                status = reply.status
                kw = {"answer": reply.as_dict(), "answer_id": uuid4(), "reply_ref": replier.send(job, grant, text),
                      "machine_id": UUID(ask.machine_id), "fault_code": ask.fault_code}
    except Exception as exc:  # noqa: BLE001 - logged as failed, never retried into a second reply
        log.warning("chat_answer_failed", extra={"fields": {"error_class": type(exc).__name__,
                                                            "platform": job.platform}})
        status, kw = "failed", {}
    backend.finish(grant, log_id, status=status, **kw)
    return status


# ---- replies over HTTP (the platforms' documented methods only) ---------------------------------------------

def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float = 10.0) -> dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https hosts only
        return json.loads(resp.read(MAX_BODY) or b"{}")


def safe_service_url(url: Any) -> Optional[str]:
    if not isinstance(url, str) or len(url) > 300:
        return None
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or not _SERVICE_HOSTS.fullmatch((u.hostname or "").lower()):
        return None
    return url if url.endswith("/") else url + "/"


class HttpReplier:
    """Slack users.info + chat.postMessage (thread_ts); a Bot Connector reply activity on Teams. Secrets from env."""

    def __init__(self, env: Mapping[str, str] = os.environ, post: Callable[..., dict[str, Any]] = _post_json):
        self.env = env
        self.post = post
        self._teams_token: Optional[tuple[str, float]] = None

    def _slack_token(self, grant: Any) -> str:
        ref = getattr(grant, "secret_ref", None)
        if ref and str(ref).startswith("env:"):
            return self.env.get(str(ref)[4:], "")
        return self.env.get("SLACK_BOT_TOKEN", "")

    def user_name(self, job: ChatJob, grant: Any) -> Optional[str]:
        user = job.reply.get("user")
        token = self._slack_token(grant) if job.platform == "slack" else ""
        if not (user and token):
            return None
        url = f"{SLACK_API}/users.info?" + urllib.parse.urlencode({"user": user})
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=5.0) as resp:  # noqa: S310 - slack.com only
            d = json.loads(resp.read(MAX_BODY) or b"{}")
        prof = (d.get("user") or {}).get("profile") or {}
        return prof.get("display_name") or prof.get("real_name") or None

    def _connector_token(self) -> str:
        if self._teams_token and self._teams_token[1] > time.time() + 60:
            return self._teams_token[0]
        tenant = self.env.get("TEAMS_APP_TENANT", "botframework.com")
        url = f"https://login.microsoftonline.com/{urllib.parse.quote(tenant)}/oauth2/v2.0/token"
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": self.env.get("TEAMS_APP_ID", ""),
                                       "client_secret": self.env.get("TEAMS_APP_PASSWORD", ""),
                                       "scope": "https://api.botframework.com/.default"}).encode()
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=10.0) as resp:  # noqa: S310 - Microsoft identity only
            d = json.loads(resp.read(MAX_BODY) or b"{}")
        self._teams_token = (d["access_token"], time.time() + float(d.get("expires_in", 3600)))
        return self._teams_token[0]

    def send(self, job: ChatJob, grant: Any, text: str) -> Optional[str]:
        if job.platform == "slack":
            token = self._slack_token(grant)
            if not token:
                raise RuntimeError("no Slack bot token configured")
            d = self.post(f"{SLACK_API}/chat.postMessage",
                          {"channel": job.reply.get("channel") or job.channel_id, "thread_ts": job.reply.get("thread_ts"),
                           "text": text, "unfurl_links": False, "unfurl_media": False},
                          {"Authorization": f"Bearer {token}"})
            if not d.get("ok"):
                raise RuntimeError(f"slack chat.postMessage: {str(d.get('error'))[:60]}")
            return d.get("ts")
        service = safe_service_url(job.reply.get("service_url"))
        conv, reply_to = job.reply.get("conversation_id"), job.reply.get("reply_to_id")
        if not (service and conv and reply_to):
            raise RuntimeError("teams reply target not valid")
        url = (f"{service}v3/conversations/{urllib.parse.quote(conv, safe='')}/activities/"
               f"{urllib.parse.quote(reply_to, safe='')}")
        d = self.post(url, {"type": "message", "text": text, "textFormat": "markdown", "replyToId": reply_to},
                      {"Authorization": f"Bearer {self._connector_token()}"})
        return d.get("id")


# ---- the store-backed backend -------------------------------------------------------------------------------

def _shelf_count(part: Any, items: Optional[list]) -> int:
    """Usable storeroom count for a key part (same rule as the API's risk route: base catalog number, compatible
    series and manufacturer)."""
    from parser import normalize_catalog_number

    total = 0
    vendor = (part.manufacturer or "").casefold()
    for it in items or ():
        base, series = normalize_catalog_number(it.raw_catalog_number or it.catalog_number)
        if base != part.catalog_number:
            continue
        series = it.series or series
        if part.series and series and part.series != series:
            continue
        maker = (it.manufacturer or "").casefold()
        if vendor and maker and vendor != maker:
            continue
        total += max(int(it.qty_on_hand or 0), 0)
    return total


def machine_context(s: Any, machine_id: UUID, tenant_id: str) -> Any:
    """What the assistant may read for one machine (bounded; each section best effort), plus line main only (a
    channel bot never reads anyone's draft). Mirrors the API's troubleshoot context."""
    import store
    import store.fault_codes as fault_codes
    from ai.features.troubleshoot import (WORDS_VERSION, FaultCodeEntry, LineSource, MachineContext, ManualPage,
                                          PartInfo, WorkOrderInfo, decode_pages)
    from jobqueue import get_documents
    from parser import normalize_catalog_number
    from parser.documents import read_pdf
    from rules.risk import LIFECYCLE_STATUSES

    machine = store.machines.get(s, machine_id)

    def safe(fn: Callable[[], Any], default: Any) -> Any:
        try:
            return fn()
        except store.StoreNotFound:
            raise
        except Exception as exc:  # noqa: BLE001 - one missing source never fails the answer
            log.warning("chat_context_section_failed", extra={"fields": {"error_class": type(exc).__name__}})
            return default

    devices = safe(lambda: store.devices.list_by_machine(s, machine_id, limit=MAX_DEVICES).items, [])
    kparts = safe(lambda: store.risk_scores.key_parts(s, machine_id), [])
    life = safe(lambda: store.catalog.latest_lifecycle(s, [k.catalog_part_id for k in kparts]), {}) if kparts else {}

    def stock():
        ids = store.risk_scores.plant_storeroom_ids(s, machine_id)
        if not ids:
            return None
        out: list = []
        for sid in ids:
            out += [r.item for r in store.storeroom.list(s, sid, limit=500).items]
            if len(out) >= MAX_STOCK_ROWS:
                break
        return out

    items = safe(stock, None)
    faults = safe(lambda: fault_codes.list_for_machine(s, machine_id), [])
    orders = safe(lambda: store.risk_scores.machine_history(s, machine_id), [])
    manuals = []
    found = safe(lambda: fault_codes.machine_manuals(s, machine_id, limit=MAX_MANUALS), [])
    stored = safe(lambda: store.manual_words.load(s, [m.document_id for m in found], WORDS_VERSION), {})
    for m in found:
        if m.document_id in stored:          # worked out when it was read: the file is not opened
            manuals.append((m, SimpleNamespace(pages=decode_pages(stored[m.document_id]))))
            continue
        try:
            manuals.append((m, read_pdf(get_documents().get(m.storage_ref, tenant_id))))
        except Exception as exc:  # noqa: BLE001 - missing or unreadable file: search the other manuals
            log.warning("chat_manual_unreadable", extra={"fields": {"error_class": type(exc).__name__}})

    parts = []
    for kp in kparts:
        rec = life.get(kp.catalog_part_id)
        status = rec.status if rec is not None and rec.status in LIFECYCLE_STATUSES else "unknown"
        bins = []
        for it in items or ():
            base, _ = normalize_catalog_number(it.raw_catalog_number or it.catalog_number)
            if base == kp.catalog_number and it.bin_location and (it.qty_on_hand or 0) > 0:
                bins.append(it.bin_location)
        parts.append(PartInfo(kp.catalog_number, kp.description, kp.manufacturer, kp.series, status,
                              rec.source_url if rec is not None and status != "unknown" else None,
                              _shelf_count(kp, items) if items is not None else None, tuple(dict.fromkeys(bins))))
    devs, firmware = [], []
    for d in devices:
        dv = getattr(d, "device", d)
        devs.append({"name": dv.name, "catalog_number": dv.catalog_number, "series": dv.series, "vendor": dv.vendor,
                     "firmware": dv.firmware, "is_controller": dv.is_controller})
        if dv.firmware:
            firmware.append(f"{dv.name} ({dv.catalog_number}) rev {dv.firmware}")
    titles = {str(m.document_id): (m.filename or "Manual") for m, _ in manuals}
    pages = [ManualPage(str(m.document_id), titles[str(m.document_id)], p.number, p.lines, getattr(p, "words", None))
             for m, pdf in manuals for p in pdf.pages]
    fcs = [FaultCodeEntry(str(f.id), f.code, f.meaning, tuple(f.causes), f.remedy,
                          str(f.source_document_id) if f.source_document_id else None,
                          getattr(f, "document_filename", None) or titles.get(str(f.source_document_id)), f.page,
                          f.quote) for f in faults]
    wos = [WorkOrderInfo(w.external_id, w.opened_at.isoformat() if w.opened_at else None,
                         w.closed_at.isoformat() if w.closed_at else None, w.description, w.failure_code,
                         w.downtime_minutes, w.type, w.part_ref) for w in orders]

    def line_main():
        from store import line_members as lm

        return [LineSource(label=a.label, id=str(a.library_item_id or a.workspace_item_id), title=a.title, text=a.text,
                           kind=a.kind, revision_label=a.revision_label)
                for a in lm.card_sources(s, machine_id) if a.label != "draft"]

    return MachineContext(str(machine.id), machine.name, getattr(machine, "oem", None), getattr(machine, "model", None),
                          getattr(machine, "category", None), firmware, devs, parts, fcs, pages, wos,
                          safe(line_main, []))


class StoreChatBackend:
    """Install lookup as the service role; everything else under RLS as the person who installed the bot."""

    def __init__(self, engine: Any, llm: Any = None):
        self.engine, self.llm = engine, llm

    def find_install(self, platform: str, workspace_id: str) -> Any:
        import store
        import store.embed_tokens as et

        with store.service_session(self.engine) as s:
            return et.find_install(s, platform, workspace_id)

    def _session(self, grant: Any):
        import store

        return store.tenant_session(self.engine, grant.tenant_id, grant.user_id)

    def begin(self, grant, *, event_id, channel_id, question, asked_by, line_id):
        import store
        import store.embed_tokens as et
        import store.machines as machines
        from ai.features.chat_answer import MachineOption

        with self._session(grant) as s:
            if line_id is not None:
                try:
                    store.lines.get(s, line_id)
                except store.StoreNotFound:
                    line_id = None                   # the mapped line is gone: treat as unmapped
            rec = et.record_ask(s, grant.install_id, event_id=event_id, channel_id=channel_id, question=question,
                                asked_by=asked_by, line_id=line_id)
            if rec is None:
                return None, []
            opts = [] if line_id is None else [MachineOption(str(m.id), m.name)
                                               for m in machines.list(s, line_id, limit=200).items]
            return rec.id, opts

    def answer(self, grant, machine_id, *, question, fault_code):
        from ai.features.troubleshoot import answer_dict, screen_question, troubleshoot

        if screen_question(" ".join(x for x in (question, fault_code) if x)).refused:
            return answer_dict(troubleshoot(None, None, question=question, fault_code=fault_code))
        with self._session(grant) as s:
            ctx = machine_context(s, machine_id, str(grant.tenant_id))
        a = troubleshoot(self.llm, ctx, question=question, fault_code=fault_code)
        _log_usage(self.engine, grant.tenant_id, "troubleshoot", a.model, a.usage)
        return answer_dict(a)

    def finish(self, grant, log_id, **kw):
        import store.embed_tokens as et

        with self._session(grant) as s:
            et.finish_ask(s, log_id, **kw)


def _log_usage(engine: Any, tenant_id: Any, feature: str, model: Optional[str], usage: Any) -> None:
    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        import store

        with store.service_session(engine) as svc:
            store.llm_call_log.record(svc, tenant_id=tenant_id, feature=feature, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=0, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the answer
        logs.log_event("llm_call_log_failed", logging.WARNING, error_class=type(exc).__name__)


# ---- wiring (overridable in tests) --------------------------------------------------------------------------

def default_llm() -> Any:
    from worker import deps

    try:
        return deps.llm()
    except Exception:  # noqa: BLE001 - not configured: rules pick the machine, the data answers
        return None


def default_backend() -> ChatBackend:
    from worker.jobs import _store_engine

    return StoreChatBackend(_store_engine(), default_llm())


_replier: Optional[HttpReplier] = None


def default_replier() -> Replier:
    global _replier
    if _replier is None:
        _replier = HttpReplier()
    return _replier


@app.task(bind=True, name=f"worker.{KIND}", acks_late=True)
def chat_answer(self, request_id: str, tenant_id: str, job_id: Optional[str] = None, **kw: Any) -> dict:
    """Retries are off on purpose for the reply: the chat log's (install, event) key makes a second run a no-op."""
    def work() -> dict:
        job = ChatJob.from_kwargs(kw)
        backend = default_backend()
        engine = getattr(backend, "engine", None)
        status = answer_chat(job, backend=backend, replier=default_replier(), llm=default_llm(),
                             link_base=os.environ.get("CHAT_WEB_BASE_URL", ""),
                             on_usage=(lambda g, f, ask: _log_usage(engine, g.tenant_id, f, ask.model, ask.usage))
                             if engine is not None else None)
        return {"status": status or "ignored", "platform": job.platform}
    return run_job(self, KIND, job_id, request_id, tenant_id, work)


__all__ = ["KIND", "UNMAPPED", "ChatJob", "HttpReplier", "StoreChatBackend", "answer_chat", "chat_answer",
           "machine_context", "safe_service_url"]
