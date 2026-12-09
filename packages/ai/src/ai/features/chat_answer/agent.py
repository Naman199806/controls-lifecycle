"""Chat answers (brief 117): a technician asks in the line's Teams or Slack channel, "F214 on robot 4".

Two steps, both bounded:

1. ``understand``: which machine on the channel's line, and which fault code. Fixed rules first (the machine's
   name or its initials, a code-shaped token or "fault 214"). Only when the rules find no single machine is the
   model asked, and its pick is checked: the machine must be on the line (one of the rules' candidates, if any)
   and the code must be in the message.
2. ``compose_reply``: the troubleshoot assistant's answer (``ai.features.troubleshoot.answer_dict``, passed in
   by the API so features stay independent) becomes a short threaded reply. Every fix, check and cause keeps
   the sources it cited, numbered; anything uncited, or anything that says a part is compatible, interchangeable
   or safe to install, is dropped. Spare status, "last time" and the safety line come from the data.

AI proposes and explains. Nothing here decides compatibility or writes to a plant system or a CMMS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from ai.core.llm import LLMClient, Message, Usage

FEATURE = "chat_answer"
MAX_FIX = 3
MAX_CHECKS = 2
MAX_LINE = 300
MAX_SPARES = 4
MAX_TOKENS = 200

SYSTEM_PROMPT = """A maintenance technician wrote a short chat message about one machine on a production line.
Pick the machine they mean from the list (by id) and the fault or alarm code they typed, if any.
Use only ids from the list. Copy the code exactly as typed; never invent one. If unsure, use null.
Reply with one JSON object and nothing else: {"machine_id": str or null, "fault_code": str or null}"""

_UNSAFE = re.compile(
    r"\b(compatible|compatibility|interchangeable|drop[- ]?in|safe to (install|use|fit)|direct replacement|"
    r"approved (replacement|substitute)|equivalent part|same as the original)\b", re.I)
_SLACK_MENTION = re.compile(r"<[@#!][^>]{1,80}>")
_TEAMS_MENTION = re.compile(r"<at>[^<]{0,80}</at>", re.I)
_TAGS = re.compile(r"<[^>]{1,200}>")
_CODE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,5}(?:-\d{1,6}|\d{2,6})[A-Za-z]?)(?![A-Za-z0-9])")
_KEYWORD_CODE = re.compile(r"\b(?:fault|alarm|error|err|code)\s*(?:no\.?|#)?\s*(\d{1,6})\b", re.I)
_WORD = re.compile(r"[a-z0-9]+")
STATUS_LABEL = {"active": "Active", "active_mature": "Active Mature", "end_of_life": "End of Life",
                "discontinued": "Discontinued"}


# ---- types ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class MachineOption:
    id: str
    name: str


@dataclass
class Ask:
    text: str
    status: str                            # ok | ambiguous | no_machine
    machine_id: Optional[str] = None
    machine_name: Optional[str] = None
    fault_code: Optional[str] = None
    candidates: list[MachineOption] = field(default_factory=list)
    via: str = "rule"                      # rule | ai
    usage: Usage = field(default_factory=Usage)
    model: Optional[str] = None


@dataclass(frozen=True)
class Line:
    text: str
    refs: tuple[int, ...]


@dataclass(frozen=True)
class Cite:
    n: int
    label: str
    kind: str


@dataclass
class ChatReply:
    status: str                            # answered | not_covered | refused
    headline: str
    fix: list[Line] = field(default_factory=list)
    checks: list[Line] = field(default_factory=list)
    cause: Optional[Line] = None
    spares: list[str] = field(default_factory=list)
    last_time: Optional[str] = None
    safety: Optional[str] = None
    note: Optional[str] = None
    citations: list[Cite] = field(default_factory=list)
    link: Optional[str] = None
    dropped: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "headline": self.headline,
                "fix": [{"text": x.text, "refs": list(x.refs)} for x in self.fix],
                "checks": [{"text": x.text, "refs": list(x.refs)} for x in self.checks],
                "cause": {"text": self.cause.text, "refs": list(self.cause.refs)} if self.cause else None,
                "spares": list(self.spares), "last_time": self.last_time, "safety": self.safety, "note": self.note,
                "citations": [{"n": c.n, "label": c.label, "kind": c.kind} for c in self.citations],
                "link": self.link, "dropped": self.dropped}


# ---- understanding -------------------------------------------------------------------------------

def strip_mentions(text: str) -> str:
    t = _TEAMS_MENTION.sub(" ", text or "")
    t = _SLACK_MENTION.sub(" ", t)
    t = _TAGS.sub(" ", t)
    return " ".join(t.split())


def find_fault_code(text: str) -> Optional[str]:
    """A code-shaped token (F214, SRVO-062, E-101) or a number after fault/alarm/error ("fault 214")."""
    m = _KEYWORD_CODE.search(text or "")
    for c in _CODE.finditer(text or ""):
        if not m or c.start() < m.start():
            return c.group(1).upper()
    return m.group(1) if m else None


def _words(text: str) -> list[str]:
    return _WORD.findall((text or "").lower())


def _initials(name: str) -> Optional[str]:
    """'Robot 4' -> 'r4'; 'Leak tester' -> None (needs a number to be unambiguous)."""
    ws = _words(name)
    if not any(w.isdigit() for w in ws):
        return None
    return "".join(w if w.isdigit() else w[0] for w in ws)


def _contains(words: list[str], phrase: list[str]) -> bool:
    n = len(phrase)
    return n > 0 and any(words[i:i + n] == phrase for i in range(len(words) - n + 1))


def pick_machine(text: str, machines: Sequence[MachineOption]) -> tuple[Optional[MachineOption], list[MachineOption]]:
    """(the machine, []) or (None, candidates). The longest name the message contains wins."""
    words = _words(text)
    joined = set(words) | {"".join(words[i:i + 2]) for i in range(len(words) - 1)}
    hits = [m for m in machines if _contains(words, _words(m.name))]
    if hits:
        best = max(hits, key=lambda m: len(_words(m.name)))
        ties = [m for m in hits if len(_words(m.name)) == len(_words(best.name))]
        if len(ties) == 1:
            return best, []
        return None, ties
    by_initials = [m for m in machines if (i := _initials(m.name)) and i in joined]
    if len(by_initials) == 1:
        return by_initials[0], []
    if len(machines) == 1:
        return machines[0], []
    common = {w for w in words if len(w) >= 3 and not w.isdigit()}
    cands = [m for m in machines if common & {w for w in _words(m.name) if not w.isdigit()}]
    return None, cands


def _norm(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


def _parse_json(text: str) -> Optional[dict[str, Any]]:
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.strip("`").removeprefix("json").strip()
    try:
        v = json.loads(t)
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def understand(llm: Optional[LLMClient], text: str, machines: Sequence[MachineOption]) -> Ask:
    clean = strip_mentions(text)[:2000]
    code = find_fault_code(clean)
    m, cands = pick_machine(clean, machines)
    if m is not None:
        return Ask(clean, "ok", m.id, m.name, code)
    ask = Ask(clean, "ambiguous" if cands else "no_machine", fault_code=code, candidates=cands)
    if llm is None or not machines:
        return ask
    listing = "\n".join(f"- {x.id}: {x.name}" for x in machines[:200])
    try:
        resp = llm.complete([Message("user", f"Machines on this line:\n{listing}\n\nMessage: {clean}")],
                            system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS)
    except Exception:  # noqa: BLE001 - provider down: the rules' answer stands
        return ask
    ask.usage, ask.model = resp.usage, resp.model or None
    got = _parse_json(resp.text) or {}
    by_id = {x.id: x for x in (cands or machines)}       # several names matched: the pick must be one of them
    pick = by_id.get(str(got.get("machine_id") or ""))
    if pick is None:
        return ask
    ai_code = got.get("fault_code")
    if not code and isinstance(ai_code, str) and _norm(ai_code) and _norm(ai_code) in _norm(clean):
        code = ai_code.strip()[:100]
    ask.status, ask.machine_id, ask.machine_name, ask.fault_code, ask.via = "ok", pick.id, pick.name, code, "ai"
    return ask


# ---- the reply -----------------------------------------------------------------------------------

def _short(text: str, limit: int = MAX_LINE) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[:limit - 1].rstrip() + "…"


def unsafe(text: str) -> bool:
    return bool(_UNSAFE.search(text or ""))


class _Refs:
    def __init__(self, citations: Sequence[dict[str, Any]]):
        self.known = {str(c.get("id")): c for c in citations if isinstance(c, dict) and c.get("id")}
        self.order: list[str] = []

    def number(self, sources: Sequence[str]) -> tuple[int, ...]:
        out = []
        for sid in sources:
            sid = str(sid)
            if sid not in self.known:
                continue
            if sid not in self.order:
                self.order.append(sid)
            out.append(self.order.index(sid) + 1)
        return tuple(dict.fromkeys(out))

    def cites(self) -> list[Cite]:
        return [Cite(i + 1, _short(self.known[s].get("label") or s, 120), str(self.known[s].get("kind") or ""))
                for i, s in enumerate(self.order)]


def _lines(items: Any, refs: _Refs, limit: int) -> tuple[list[Line], int]:
    out, dropped = [], 0
    for it in items or []:
        if not isinstance(it, dict):
            continue
        text = _short(it.get("text") or "")
        nums = refs.number(it.get("sources") or [])
        if not text or not nums or unsafe(text):
            dropped += 1
            continue
        if len(out) < limit:
            out.append(Line(text, nums))
    return out, dropped


def _spare(p: dict[str, Any]) -> Optional[str]:
    cat = _short(p.get("catalog_number") or "", 60)
    if not cat:
        return None
    n = p.get("qty_on_shelf")
    bins = [b for b in (p.get("bins") or []) if b][:3]
    if n is None:
        shelf = "shelf count unknown"
    elif n > 0:
        shelf = f"{n} on the shelf" + (f" ({', '.join(bins)})" if bins else "")
    else:
        shelf = "none on the shelf"
    label = STATUS_LABEL.get(str(p.get("lifecycle_status") or ""))
    return f"{cat}: {shelf}" + (f" · {label}" if label else "")


def _last_time(w: dict[str, Any], refs: _Refs) -> Optional[str]:
    desc = _short(w.get("description") or "", 160)
    if not desc or unsafe(desc):
        return None
    when = (w.get("closed_at") or w.get("opened_at") or "")[:10]
    mins = w.get("downtime_minutes")
    nums = refs.number([w.get("source")]) if w.get("source") else ()
    text = f"{w.get('work_order')}" + (f" ({when})" if when else "") + f": {desc}"
    if mins:
        text += f" · {mins} min down"
    return text + ("".join(f" [{n}]" for n in nums))


def compose_reply(answer: dict[str, Any], *, machine_name: str, link: Optional[str]) -> ChatReply:
    """A troubleshoot answer (answer_dict) -> a short reply where every line keeps its numbered sources."""
    code = answer.get("fault_code")
    headline = f"{machine_name}" + (f" · {code}" if code else "")
    if answer.get("refused"):
        return ChatReply("refused", headline, note=_short(answer.get("refusal") or "I can't help with that.", 400),
                         link=link)
    refs = _Refs(answer.get("citations") or [])
    fix, d1 = _lines(answer.get("fix_steps"), refs, MAX_FIX)
    checks, d2 = _lines(answer.get("checks"), refs, MAX_CHECKS)
    causes, d3 = _lines(answer.get("causes"), refs, 1)
    last = None
    for w in answer.get("last_time") or []:
        if isinstance(w, dict) and (last := _last_time(w, refs)):
            break
    spares = [x for x in (_spare(p) for p in (answer.get("parts") or [])[:MAX_SPARES] if isinstance(p, dict)) if x]
    safety_lines = [s.get("text") for s in answer.get("safety") or [] if isinstance(s, dict) and s.get("text")]
    reply = ChatReply("answered", headline, fix=fix, checks=checks, cause=causes[0] if causes else None,
                      spares=spares, last_time=last, safety=_short(safety_lines[0], 300) if safety_lines else None,
                      citations=refs.cites(), link=link, dropped=d1 + d2 + d3)
    if not (fix or checks or causes or last):
        reply.status = "not_covered"
        reply.note = _short(answer.get("not_covered") or
                            "The manuals, fault tables and work orders on file do not cover this.", 400)
    return reply


def reply_markdown(r: ChatReply, *, flavor: str = "markdown") -> str:
    """Plain text with light markup: ``markdown`` (Teams) or ``slack`` (mrkdwn)."""
    b = (lambda t: f"*{t}*") if flavor == "slack" else (lambda t: f"**{t}**")

    def refs(x: Line) -> str:
        return "".join(f" [{n}]" for n in x.refs)

    out = [b(r.headline)]
    if r.note:
        out.append(r.note)
    if r.safety:
        out.append(f"⚠ {r.safety}")
    if r.fix:
        out.append(b("Fix"))
        out += [f"{i}. {x.text}{refs(x)}" for i, x in enumerate(r.fix, 1)]
    if r.checks:
        out.append(b("Check first"))
        out += [f"• {x.text}{refs(x)}" for x in r.checks]
    if r.cause:
        out.append(f"{b('Likely cause')}: {r.cause.text}{refs(r.cause)}")
    if r.last_time:
        out.append(f"{b('Last time')}: {r.last_time}")
    if r.spares:
        out.append(b("Spares"))
        out += [f"• {s}" for s in r.spares]
    if r.citations:
        out.append(b("Sources"))
        out += [f"[{c.n}] {c.label}" for c in r.citations]
    if r.link:
        out.append(f"<{r.link}|Open in Racklore>" if flavor == "slack" else f"[Open in Racklore]({r.link})")
    out.append("_Suggested from your plant's records, with sources. A person confirms every fix and part._")
    return "\n".join(out)[:3400]


__all__ = ["Ask", "ChatReply", "Cite", "FEATURE", "Line", "MachineOption", "SYSTEM_PROMPT", "compose_reply",
           "find_fault_code", "pick_machine", "reply_markdown", "strip_mentions", "understand", "unsafe"]
