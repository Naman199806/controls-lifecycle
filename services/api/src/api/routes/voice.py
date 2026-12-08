"""Hands-free voice on the floor (brief 96): one line's voice mode.

POST /lines/{id}/voice      words (from the browser's speech recognition, or typed) -> what was understood,
                            and either the answer read aloud, a confirm card, a question back, or a refusal

Line-first: every request names the line; machines are matched among that line's machines only. Naming a
machine of another line is refused, never acted on (the person's line access is the line they opened,
inside their tenant's RLS). Intents map to existing APIs:

  ask_fault      the machine's confirmed fault-code library (brief 73), with the lockout/tagout reminder
  current_fault  the line's live machine states (brief 86)
  ask_stock      part availability (brief 90): on the shelf, where, lead time
  open_incident  confirm card -> POST /incidents                        (brief 88)
  log_event      confirm card -> POST /incidents/{id}/events            (opens the incident first if none)
  handover       confirm card -> POST /incidents/{id}/events kind handover

This route never writes. Anything that changes data comes back as a confirm card: the exact calls to the
existing endpoints, read back aloud (numbers digit by digit), sent by the client only after the person says
or taps Confirm. Fixed rules pick the intent and screen safety (no bypass, no controller writes); a model may
propose an intent the rules missed (labelled AI suggestion, needs review). No audio reaches the server: the
browser turns speech into text. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Literal, Optional, Sequence
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["voice"])
log = logging.getLogger("api.voice")

MAX_MACHINES = 200
MAX_OUTSIDE = 500
RULES_LABEL = "Fixed rules: understood from your words"
AI_LABEL = "AI suggestion · needs review"

Status = Literal["answer", "confirm", "clarify", "refused"]
RefusalKind = Literal["safety", "read_only", "outside_line"]


# ---- schemas ------------------------------------------------------------------------------

class VoiceIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000, description="What was said (speech-to-text) or typed")
    language: str = Field(default="en", max_length=20, description="BCP 47 tag or code: en, es, pt, hi, vi, zh")
    machine_id: Optional[UUID] = Field(default=None, description="The machine the person is standing at, if picked")
    use_ai: bool = Field(default=True, description="Let a model propose an intent when the fixed rules miss")


class VoiceMachineRefOut(BaseModel):
    id: str
    name: str
    href: str


class SlotsOut(BaseModel):
    fault_code: Optional[str] = None
    catalog_number: Optional[str] = None
    event_kind: Optional[Literal["action", "check", "part_used", "measurement", "note"]] = None
    result: Optional[Literal["worked", "did_not_work"]] = None
    value: Optional[float] = None
    unit: Optional[str] = None
    handover_to: Optional[str] = None


class AnswerLineOut(BaseModel):
    text: str
    source: Optional[str] = Field(default=None, description="Where it comes from (manual page, storeroom, live)")
    href: Optional[str] = None


class ApiCallOut(BaseModel):
    method: Literal["POST"]
    path: str = Field(description="An existing endpoint. '{incident_id}' is the id the previous call returned")
    body: dict[str, Any]
    label: str


class VoiceConfirmOut(BaseModel):
    title: str
    lines: list[str] = Field(description="What will be saved, one fact per line")
    readback: str = Field(description="Shown and read aloud before saving")
    speak: str = Field(description="The read-back for speech synthesis: numbers digit by digit")
    hint: str
    incident_id: Optional[str] = Field(description="The open incident this adds to; null when one is opened first")
    calls: list[ApiCallOut] = Field(description="Sent in order by the client after the person confirms")


class VoiceSafetyOut(BaseModel):
    key: str
    text: str
    source: str


class VoiceLinkOut(BaseModel):
    label: str
    href: str


class VoiceOut(BaseModel):
    line_id: UUID
    line_name: str
    language: str
    speech_locale: str
    transcript: str
    intent: Literal["ask_fault", "current_fault", "ask_stock", "log_event", "handover", "open_incident", "unknown"]
    status: Status
    machine: Optional[VoiceMachineRefOut]
    slots: SlotsOut
    say: str = Field(description="The reply as text")
    speak: str = Field(description="The reply for speech synthesis: numbers digit by digit")
    answer: list[AnswerLineOut]
    confirm: Optional[VoiceConfirmOut]
    candidates: list[VoiceMachineRefOut] = Field(description="Machines to pick from when the name was ambiguous")
    refusal_kind: Optional[RefusalKind]
    safety: list[VoiceSafetyOut]
    links: list[VoiceLinkOut]
    source: Literal["rules", "ai"]
    ai_status: Literal["not_needed", "used", "not_configured", "failed", "unparsed"]
    label: str


# ---- data the route reads (overridable in tests) -----------------------------------------------

@dataclass(frozen=True)
class LineInfo:
    id: UUID
    name: str
    plant_id: Optional[UUID]


class StoreVoiceData:
    """Reads through the store with the caller's tenant (RLS). Each read is bounded."""

    def __init__(self, principal: Any):
        self.principal = principal

    def line(self, line_id: UUID) -> LineInfo:
        import store

        with tenant_db(self.principal) as s:
            line = store.lines.get(s, line_id)              # 404 for a missing or other-tenant line
        return LineInfo(line.id, line.name, getattr(line, "plant_id", None))

    def machines(self, line_id: UUID) -> list[tuple[str, str]]:
        import store

        with tenant_db(self.principal) as s:
            return [(str(m.id), m.name) for m in store.machines.list(s, line_id=line_id, limit=MAX_MACHINES).items]

    def outside(self, line: LineInfo) -> list[tuple[str, str]]:
        """Machines on the plant's other lines: named, they are refused rather than misheard as unknown."""
        import store

        if line.plant_id is None:
            return []
        out: list[tuple[str, str]] = []
        with tenant_db(self.principal) as s:
            for other in store.lines.list(s, plant_id=line.plant_id, limit=100).items:
                if other.id == line.id:
                    continue
                out += [(str(m.id), m.name) for m in store.machines.list(s, line_id=other.id, limit=100).items]
                if len(out) >= MAX_OUTSIDE:
                    break
        return out[:MAX_OUTSIDE]

    def fault(self, machine_id: UUID, code: str) -> list[Any]:
        from store import fault_codes

        with tenant_db(self.principal) as s:
            return list(fault_codes.lookup(s, machine_id, code))

    def stock(self, catalog: str, plant_id: Optional[UUID]) -> Any:
        """brief 90's availability line for one part (PartAvailabilityOut), or None."""
        import store
        import store.availability  # noqa: F401

        from .availability import _lead_times, part_out

        with tenant_db(self.principal) as s:
            parts = store.availability.for_catalog_numbers(s, [catalog])
        return part_out(parts[0], plant_id, _lead_times()) if parts else None

    def live(self, machine_ids: Sequence[str]) -> dict[str, Any]:
        import store

        live = getattr(store, "live", None)
        if live is None or not hasattr(live, "machine_states") or not machine_ids:
            return {}
        with tenant_db(self.principal) as s:
            got = live.machine_states(s, [UUID(m) for m in machine_ids])
        return {str(k): v for k, v in got.items()}

    def open_incident(self, machine_id: UUID) -> Optional[Any]:
        from store import incidents

        with tenant_db(self.principal) as s:
            page = incidents.list_incidents(s, status=["open", "monitoring"], machine_id=machine_id, limit=1)
        return page.items[0] if page.items else None


def get_voice_data() -> Callable[[Any], Any]:
    """Overridable in tests. Returns principal -> data reader."""
    return StoreVoiceData


def get_voice_llm():
    """The provider, or None when none is configured (the rules alone then decide)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


# ---- building the reply (pure given the data) ---------------------------------------------------

def _mref(mid: str, name: str) -> VoiceMachineRefOut:
    return VoiceMachineRefOut(id=mid, name=name, href=f"/machines/{quote(mid)}")


def _minutes(since: Optional[datetime], now: datetime) -> Optional[int]:
    if since is None:
        return None
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    return max(int((now - since).total_seconds() // 60), 0)


def answer_fault(intent: Any, rows: Sequence[Any], lang: str) -> tuple[list[AnswerLineOut], str]:
    from ai.features.voice import say

    code, machine = intent.fault_code, intent.machine_name
    href = f"/machines/{quote(intent.machine_id)}/troubleshoot?code={quote(code)}"
    if not rows:
        text = say("fault_unknown", lang, code=code, machine=machine)
        return [AnswerLineOut(text=text, href=href)], text
    f = rows[0]
    doc = getattr(f, "document_filename", None) or "manual"
    source = say("fault_source", lang, document=doc, page=f.page)
    lines = [AnswerLineOut(text=say("fault_answer", lang, code=f.code, machine=machine,
                                    meaning=(f.meaning or "").rstrip(". ")), source=source, href=href)]
    if f.causes:
        lines.append(AnswerLineOut(text=say("fault_causes", lang, causes="; ".join(f.causes[:3])), source=source,
                                   href=href))
    if f.remedy:
        lines.append(AnswerLineOut(text=say("fault_remedy", lang, remedy=f.remedy.rstrip(". ")), source=source,
                                   href=href))
    return lines, " ".join(x.text for x in lines)


def answer_live(machines: Sequence[tuple[str, str]], states: dict[str, Any], focus: Optional[str], line_name: str,
                lang: str, now: datetime) -> tuple[list[AnswerLineOut], str]:
    from ai.features.voice import say

    def one(mid: str, name: str) -> AnswerLineOut:
        st = states.get(mid)
        state = st.state if st is not None and st.state in ("running", "stopped", "faulted", "idle") else "unknown"
        text = say("live_state", lang, machine=name, state=say(f"state_{state}", lang))
        if st is not None and state != "running":
            reason = " ".join(x for x in (st.reason_code, st.reason_text) if x)
            if reason:
                text += say("live_reason", lang, reason=reason)
        mins = _minutes(getattr(st, "since", None), now) if st is not None and state != "unknown" else None
        text += say("live_for", lang, minutes=mins) if mins is not None else "."
        return AnswerLineOut(text=text, source=f"Live: {st.source}" if st is not None and st.source else None,
                             href=f"/machines/{quote(mid)}")

    if focus is not None:
        name = next((n for m, n in machines if m == focus), focus)
        lines = [one(focus, name)]
    elif not states:
        text = say("live_none", lang, line=line_name)
        lines = [AnswerLineOut(text=text)]
    else:
        down = [(m, n) for m, n in machines
                if states.get(m) is not None and states[m].state in ("stopped", "faulted")]
        if down:
            lines = [one(m, n) for m, n in down[:5]]
        else:
            lines = [AnswerLineOut(text=say("live_all_running", lang, count=len(states), line=line_name))]
    return lines, " ".join(x.text for x in lines)


def answer_stock(part: Any, catalog: str, lang: str) -> tuple[list[AnswerLineOut], str]:
    from ai.features.voice import say

    href = f"/spares?q={quote(catalog)}"
    if part is None or part.on_shelf_total <= 0:
        lines = [AnswerLineOut(text=say("stock_none", lang, part=catalog), source="Storeroom", href=href)]
    else:
        where = ", ".join(
            say("stock_where", lang, qty=x.quantity, room=x.storeroom_name)
            + (f" ({say('stock_bin', lang, bin=x.bin)})" if x.bin else "") for x in part.on_shelf[:2])
        lines = [AnswerLineOut(text=say("stock_some", lang, part=catalog, count=part.on_shelf_total, where=where),
                               source="Storeroom", href=href)]
    if part is not None and part.lead_time is not None and part.on_shelf_total <= 0:
        lines.append(AnswerLineOut(text=say("stock_lead", lang, days=part.lead_time.days),
                                   source=part.lead_time.source))
    if part is not None and part.other_plants_summary:
        lines.append(AnswerLineOut(text=say("stock_other", lang, other=part.other_plants_summary),
                                   source="Storeroom"))
    lines.append(AnswerLineOut(text=say("stock_rule", lang)))
    return lines, " ".join(x.text for x in lines)


def _event_body(intent: Any) -> dict[str, Any]:
    kind = intent.event_kind or "note"
    body: dict[str, Any] = {"kind": kind, "text": intent.note[:4000], "data": {"via": "voice"}}
    if kind in ("action", "part_used") and intent.result:
        body["result"] = intent.result
    if kind == "part_used":
        body["data"]["catalog"] = intent.catalog_number
        body["data"]["qty"] = 1
    if kind == "measurement":
        body["data"]["value"] = intent.value
        if intent.unit:
            body["data"]["unit"] = intent.unit
    return body


def confirm_card(intent: Any, incident: Optional[Any], lang: str) -> VoiceConfirmOut:
    """The read-back and the exact calls to the existing incident endpoints. Nothing is sent from here."""
    from ai.features.voice import say, speakable

    machine = intent.machine_name
    calls: list[ApiCallOut] = []
    lines: list[str] = []
    incident_id = str(incident.id) if incident is not None else None
    if intent.kind == "open_incident" or incident is None:
        title = (intent.note if intent.kind != "open_incident" else "") or (
            f"{intent.fault_code} on {machine}" if intent.fault_code else f"Breakdown on {machine}")
        open_body: dict[str, Any] = {"title": title[:200], "machine_id": intent.machine_id, "severity": 2}
        if intent.fault_code:
            open_body["fault_code"] = intent.fault_code
        calls.append(ApiCallOut(method="POST", path="/incidents", body=open_body, label="Open incident"))
        code = say("code_suffix", lang, code=intent.fault_code) if intent.fault_code else ""
        open_line = say("confirm_open_incident", lang, machine=machine, code=code)
        if intent.kind != "open_incident":
            lines.append(say("no_open_incident", lang, machine=machine))
        else:
            lines.append(open_line)
    target = "{incident_id}" if incident_id is None else incident_id
    if intent.kind == "log_event":
        body = _event_body(intent)
        calls.append(ApiCallOut(method="POST", path=f"/incidents/{target}/events", body=body, label="Log event"))
        lines.append(say("confirm_event", lang, machine=machine, kind=say(f"kind_{body['kind']}", lang),
                         text=intent.note))
        if body["kind"] == "part_used":
            lines.append(say("confirm_part", lang, catalog=intent.catalog_number))
        if body["kind"] == "measurement":
            lines.append(say("confirm_value", lang, value=f"{intent.value:g}", unit=intent.unit or ""))
        if body.get("result"):
            lines.append(say("confirm_result", lang, result=say(f"result_{body['result']}", lang)))
    elif intent.kind == "handover":
        to = intent.handover_to or say("next_shift", lang)
        body = {"kind": "handover", "text": intent.note[:4000],
                "data": {"from": "Voice handover", "to": to, "via": "voice"}}
        calls.append(ApiCallOut(method="POST", path=f"/incidents/{target}/events", body=body, label="Hand over"))
        lines.append(say("confirm_handover", lang, machine=machine, to=to, text=intent.note))
    readback = " ".join(x.strip() for x in lines)
    hint = say("confirm_hint", lang)
    title = calls[-1].label
    return VoiceConfirmOut(title=title, lines=lines, readback=readback, speak=speakable(readback + " " + hint, lang),
                      hint=hint, incident_id=incident_id, calls=calls)


# ---- the route ----------------------------------------------------------------------------

def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.voice import FEATURE

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the answer
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


def _refused_by_troubleshoot(text: str) -> Optional[str]:
    """Brief 73's English screen on the same words: 'safety' / 'read_only' / None."""
    from ai.features.troubleshoot import screen_question

    got = screen_question(text)
    if not got.refused:
        return None
    return "read_only" if got.reason == "controller_write" else "safety"


@router.post("/lines/{line_id}/voice", response_model=VoiceOut)
def voice(line_id: UUID, body: VoiceIn, principal=Depends(require("plant:read")),
          data_for=Depends(get_voice_data), llm=Depends(get_voice_llm)) -> VoiceOut:
    from ai.features.voice import (
        GUARD_SOURCE, SPEECH_LOCALES, WRITES, MachineName, loto, normalize_language, parse,
        propose_intent, say, screen, speakable,
    )

    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Say or type something")
    lang = normalize_language(body.language)
    data = data_for(principal)
    line = data.line(line_id)                                   # 404 for another tenant's line
    inside = [MachineName(m, n) for m, n in data.machines(line_id)]
    by_id = {m.id: m for m in inside}
    session = None
    if body.machine_id is not None:
        session = by_id.get(str(body.machine_id))
        if session is None:
            raise HTTPException(403, "That machine is not on this line")

    def reply(intent: Any, status: Status, said: str, *, answer: Sequence[AnswerLineOut] = (),
              confirm: Optional[VoiceConfirmOut] = None, refusal: Optional[RefusalKind] = None,
              safety: Sequence[VoiceSafetyOut] = (), links: Sequence[VoiceLinkOut] = (),
              candidates: Sequence[VoiceMachineRefOut] = (), ai_status: str = "not_needed") -> VoiceOut:
        machine = _mref(intent.machine_id, intent.machine_name) if intent.machine_id and status != "refused" else None
        src = getattr(intent, "source", "rules")
        speak = confirm.speak if confirm is not None else speakable(said, lang)
        return VoiceOut(
            line_id=line.id, line_name=line.name, language=lang, speech_locale=SPEECH_LOCALES[lang], transcript=text,
            intent=intent.kind, status=status, machine=machine,
            slots=SlotsOut(fault_code=intent.fault_code, catalog_number=intent.catalog_number,
                           event_kind=intent.event_kind, result=intent.result, value=intent.value, unit=intent.unit,
                           handover_to=intent.handover_to),
            say=said, speak=speak, answer=list(answer), confirm=confirm, candidates=list(candidates),
            refusal_kind=refusal, safety=list(safety), links=list(links), source=src, ai_status=ai_status,
            label=AI_LABEL if src == "ai" else RULES_LABEL)

    # 1. Safety first, before anything is looked up or any model is called.
    guard = screen(text, lang)
    kind = guard.kind if guard.refused else _refused_by_troubleshoot(text)
    if kind is not None:
        from ai.features.voice import Intent

        stub = Intent(kind="unknown", language=lang, transcript=text)
        said = say("refuse_" + kind, lang)
        src = GUARD_SOURCE
        log.info("voice_refused", extra={"refusal": kind})
        safety = [VoiceSafetyOut(key="guards", text=say("guards", lang), source=src)] if kind == "safety" else []
        return reply(stub, "refused", said, refusal=kind, safety=safety)

    # 2. Fixed rules; the model only when they did not understand.
    outside = [MachineName(m, n) for m, n in data.outside(line)]
    intent = parse(text, lang, inside, session_machine=session, outside=outside)
    ai_status = "not_needed"
    if intent.kind == "unknown" and body.use_ai and intent.outside_machine is None:
        if principal.has_scope("ai:use"):
            started = time.monotonic()
            got = propose_intent(llm, text, lang, inside)
            ai_status = got.status
            _log_usage(principal, got.model, got.usage, int((time.monotonic() - started) * 1000))
            if got.intent.kind != "unknown":
                intent = got.intent
                if intent.machine_id is None and session is not None and intent.kind != "ask_stock":
                    from ai.features.voice import with_machine
                    intent = with_machine(intent, session)
        else:
            ai_status = "not_configured"
    log.info("voice_intent", extra={"intent": intent.kind, "source": intent.source, "problem": intent.problem,
                                    "language": lang, "ai_status": ai_status})

    # 3. Machines outside the line: refused.
    if intent.problem == "outside_line":
        said = say("outside_line", lang, machine=intent.outside_machine, line=line.name)
        return reply(intent, "refused", said, refusal="outside_line", ai_status=ai_status)

    # 4. Ask back when something is missing.
    if intent.kind == "unknown" or intent.problem is not None:
        problem = intent.problem or "not_understood"
        cands = [_mref(m.id, m.name) for m in inside if m.name in intent.candidates]
        if problem == "ambiguous_machine":
            said = say("ambiguous_machine", lang, names=", ".join(c.name for c in cands))
        else:
            said = say(problem, lang)
        if problem == "needs_machine":
            cands = [_mref(m.id, m.name) for m in inside[:12]]
        return reply(intent, "clarify", said, candidates=cands, ai_status=ai_status)

    note = loto(lang)
    loto_out = VoiceSafetyOut(key=note.key, text=note.text, source=note.source)

    # 5. Reads: answered now, from the existing data.
    if intent.kind == "ask_fault":
        lines, said = answer_fault(intent, data.fault(UUID(intent.machine_id), intent.fault_code), lang)
        links = [VoiceLinkOut(label="Open troubleshoot",
                         href=f"/machines/{quote(intent.machine_id)}/troubleshoot?code={quote(intent.fault_code)}")]
        return reply(intent, "answer", said + " " + note.text, answer=lines, safety=[loto_out], links=links,
                     ai_status=ai_status)
    if intent.kind == "current_fault":
        ids = [intent.machine_id] if intent.machine_id else [m.id for m in inside]
        states = data.live(ids)
        lines, said = answer_live([(m.id, m.name) for m in inside], states, intent.machine_id, line.name, lang,
                                  datetime.now(timezone.utc))
        links = [VoiceLinkOut(label="Open live view", href=f"/lines/{quote(str(line.id))}/live")]
        return reply(intent, "answer", said, answer=lines, links=links, ai_status=ai_status)
    if intent.kind == "ask_stock":
        part = data.stock(intent.catalog_number, line.plant_id)
        lines, said = answer_stock(part, intent.catalog_number, lang)
        links = [VoiceLinkOut(label="Open spares", href=f"/spares?q={quote(intent.catalog_number)}")]
        return reply(intent, "answer", said, answer=lines, links=links, ai_status=ai_status)

    # 6. Writes: a confirm card; the client sends the calls after the person confirms.
    assert intent.kind in WRITES
    if not principal.has_scope("plant:write"):
        raise HTTPException(403, "Missing scope: plant:write")
    incident = None if intent.kind == "open_incident" else data.open_incident(UUID(intent.machine_id))
    card = confirm_card(intent, incident, lang)
    safety = [loto_out] if intent.kind == "log_event" and intent.event_kind in ("action", "part_used") else []
    links = [VoiceLinkOut(label="Open incident", href=f"/incidents/{quote(str(incident.id))}")] if incident else []
    if intent.source == "ai":
        card = card.model_copy(update={"lines": [say("ai_parsed", lang), *card.lines]})
    return reply(intent, "confirm", card.readback, confirm=card, safety=safety, links=links, ai_status=ai_status)


__all__ = ["StoreVoiceData", "VoiceOut", "answer_fault", "answer_live", "answer_stock", "confirm_card",
           "get_voice_data", "get_voice_llm", "router"]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
ConfirmOut = VoiceConfirmOut
LinkOut = VoiceLinkOut
MachineRefOut = VoiceMachineRefOut
SafetyOut = VoiceSafetyOut
