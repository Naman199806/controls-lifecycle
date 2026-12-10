"""A short first message to a prospect (brief 142), drafted for the founder to copy. Never sent by Racklore.

The model sees only what is in the prospect's record (organisation, type, person, role, place, source, notes, stage)
and the one-line description of what Racklore does. Deterministic post-checks decide whether the draft is shown:

* no number that is not in the record (no invented results, prices, percentages or dates);
* no email address or link (the founder adds their own);
* nothing that calls a part compatible or safe, advises bypassing a guard, or talks about writing to a controller;
* at most ``MAX_CHARS`` characters.

Without a provider, or when it fails or the draft fails a check, there is no draft and a status saying why: the
founder writes the message. AI proposes; a person reads, edits and sends it from their own email.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Literal, Optional

from ai.core.llm import LLMClient, Message, Usage

log = logging.getLogger(__name__)

FEATURE = "outreach_draft"
LABEL = "AI draft · needs review · uses only this record · Racklore never sends it"
MAX_CHARS = 700
MAX_FIELD = 600
MAX_TOKENS = 500
WHAT_WE_DO = ("Racklore puts what a technician needs at a line stop (manuals, PLC code, past work orders, who fixed it "
              "last time) in one place for one packaging or bottling line, so stops are fixed faster. Read-only "
              "toward plant systems. We are looking for plants for a free 30-day pilot on one line.")

DraftStatus = Literal["ok", "not_configured", "failed", "rejected"]

SYSTEM_PROMPT = """You draft a short first message from a startup founder to one person at a manufacturing \
organisation. The founder will read it, edit it and send it from their own email; you never send anything.
Use only the facts in the record you are given and the description of the product. Do not invent results, numbers,
customers, prices, dates, mutual contacts or events. If the record has notes, you may refer to them plainly.
Keep it under 120 words, plain and respectful, no hype, no exclamation marks, one clear ask (a short call).
Never say a part is compatible or safe to install. Never suggest writing to a PLC, robot or drive.
Do not include links or email addresses. Do not add a signature block beyond the founder's first-person voice.
Reply with one JSON object and nothing else: {"subject": str, "body": str}
"""


@dataclass(frozen=True)
class ProspectFacts:
    organisation: str
    kind: str                       # a plain label: "Plant", "Manufacturing group", ...
    person_name: Optional[str] = None
    person_role: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    source: Optional[str] = None
    notes: Optional[str] = None
    stage: Optional[str] = None     # a plain label: "Contacted", "Conversation held", ...


@dataclass(frozen=True)
class OutreachDraft:
    status: DraftStatus
    subject: str = ""
    body: str = ""
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    label: str = LABEL


_COMPAT = re.compile(r"\b(compatib\w*|drop-?in|safe to install|approved replacement|equivalent part)\b", re.I)
_SAFETY = re.compile(r"\b(bypass\w*|jumper\w*|defeat\w* the)\b", re.I)
_CONTROLLER = re.compile(r"\b(download|write|push|upload)\w*\b[^.]{0,40}\b(to|into) (the )?(plc|controller|robot|drive)",
                         re.I)
_LINK = re.compile(r"(https?://|www\.|\b[^@\s]+@[^@\s]+\.[a-z]{2,}\b)", re.I)
_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def _clip(v: Optional[str]) -> str:
    return re.sub(r"\s+", " ", v or "").strip()[:MAX_FIELD]


def _record(f: ProspectFacts) -> str:
    parts = [("Organisation", f.organisation), ("Type", f.kind), ("Person", f.person_name), ("Role", f.person_role),
             ("City", f.city), ("State", f.state), ("How we met", f.source), ("Notes", f.notes),
             ("Where we are", f.stage)]
    return "\n".join(f"{k}: {_clip(v)}" for k, v in parts if _clip(v))


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM.findall(text)}


def check(subject: str, body: str, facts: ProspectFacts) -> Optional[str]:
    """Why a draft may not be shown, or None."""
    text = f"{subject}\n{body}"
    if not body.strip():
        return "the draft was empty"
    if len(subject) + len(body) > MAX_CHARS:
        return f"the draft was longer than {MAX_CHARS} characters"
    if _COMPAT.search(text):
        return "the draft talked about parts being compatible or safe"
    if _SAFETY.search(text) or _CONTROLLER.search(text):
        return "the draft talked about bypassing safety or writing to a controller"
    if _LINK.search(text):
        return "the draft contained a link or an email address"
    allowed = _numbers(_record(facts)) | _numbers(WHAT_WE_DO)
    invented = sorted(_numbers(text) - allowed)
    if invented:
        return f"the draft used numbers that are not in the record ({', '.join(invented)})"
    return None


def _parse(text: str) -> Optional[tuple[str, str]]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("body"), str):
        return None
    subject = data.get("subject") if isinstance(data.get("subject"), str) else ""
    return subject.strip(), data["body"].strip()


def draft_first_message(llm: Optional[LLMClient], facts: ProspectFacts) -> OutreachDraft:
    """A draft for the founder to copy, or a status saying why there is none."""
    if llm is None:
        return OutreachDraft(status="not_configured", message="No AI provider is configured; write the message "
                                                              "yourself.")
    msg = Message(role="user", text=f"Product: {WHAT_WE_DO}\n\nRecord:\n{_record(facts)}")
    try:
        resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.2)
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades this feature, never the pipeline
        log.warning("outreach_draft_llm_failed", extra={"error_class": type(exc).__name__})
        return OutreachDraft(status="failed", message="The AI provider did not answer; try again or write it yourself.")
    got = _parse(resp.text)
    if got is None:
        return OutreachDraft(status="failed", message="The AI reply was not a draft; try again.", model=resp.model,
                             usage=resp.usage)
    subject, body = got
    why = check(subject, body, facts)
    if why:
        return OutreachDraft(status="rejected", message=f"The draft was not shown: {why}.", model=resp.model,
                             usage=resp.usage)
    return OutreachDraft(status="ok", subject=subject, body=body, model=resp.model, usage=resp.usage)


__all__ = ["FEATURE", "LABEL", "MAX_CHARS", "OutreachDraft", "ProspectFacts", "SYSTEM_PROMPT", "WHAT_WE_DO", "check",
           "draft_first_message"]
