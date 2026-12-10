"""Job brief (brief 155): at most five lines before a job, every line citing a record it was given.

The records come from :func:`.select.select_records` (a fixed rule). This module only writes the sentences:

* one bounded LLM call writes one sentence for each of ``meaning``, ``fixes``, ``part`` and ``back_up`` that has a
  record, in the reader's language; the reply is JSON with short record ids ([R1], [R2], ...);
* fixed post-checks keep a sentence only if it cites a record *of its own slot* that it was given, names no part
  number or code that is not in those records, and does not call a part compatible, advise a bypass or a write to a
  controller; anything else is dropped (and listed);
* a slot whose AI sentence was dropped, or every slot when no provider is configured or it fails, gets a sentence
  written from the record by a fixed template (``origin="rules"``), so the brief still works without AI;
* the **safety** line is never written by AI: it is a fixed sentence citing the machine's LOTO procedure, and in
  Spanish it carries the English source text too (brief 131: safety text is never only a machine translation).

No record, no line. AI proposes and explains; it never says a part is compatible or safe to install.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Literal, Optional, Sequence

from ai.core.llm import LLMClient, Message, Usage

from .checks import LANGUAGE_NAMES, clean, invented_codes, normalize_language, parse_json, unsafe
from .select import SLOTS, BriefRecord, Slot, StopFacts

log = logging.getLogger(__name__)

FEATURE = "job_brief"
LABEL = "Job brief · records picked by a fixed rule · AI writes the sentences · every line cites a record"
MAX_LINES = 5
MAX_LINE = 320
MAX_TOKENS = 700
AI_SLOTS: tuple[Slot, ...] = ("meaning", "fixes", "part", "back_up")

AiStatus = Literal["ok", "not_configured", "failed", "no_records"]
Origin = Literal["ai", "rules"]

SLOT_LABELS = {
    "en": {"meaning": "What it meant last time", "fixes": "Fixes that worked", "part": "Part and bin",
           "back_up": "Expected back-up time", "safety": "Safety"},
    "es": {"meaning": "Qué significó la última vez", "fixes": "Arreglos que funcionaron", "part": "Pieza y ubicación",
           "back_up": "Tiempo esperado para arrancar", "safety": "Seguridad"},
}

SYSTEM_PROMPT = """You write a short job brief for a maintenance technician before they start work on a stopped machine.
You are given records, each with an id in brackets like [R2], a slot and its facts. Write at most one sentence per
slot (meaning, fixes, part, back_up), only for slots that have records, in {language}. Rules:
- Use only the facts in the records. Never add a cause, fix, part, bin, time or number that is not in them.
- Every sentence cites the ids of the records it rests on, from its own slot only: "cites": ["R2"].
- Copy part numbers, fault codes, bins and tag names exactly; never translate them.
- Quote a fix in its own words when it is in another language; do not reword it into a new instruction.
- Never say a part is compatible, equivalent or safe to install. Never suggest bypassing a guard, interlock or
  safety circuit, and never suggest writing to a PLC, robot or drive. Do not write a safety line: it is added for you.
Reply with one JSON object and nothing else:
{{"lines": [{{"slot": "meaning" | "fixes" | "part" | "back_up", "text": str, "cites": [str]}}]}}
"""


@dataclass(frozen=True)
class BriefLine:
    slot: Slot
    text: str
    cites: tuple[str, ...]                     # record refs ("incident:<id>", ...)
    origin: Origin
    source_text: Optional[str] = None          # safety in Spanish: the English source sentence


@dataclass(frozen=True)
class BriefResult:
    lines: tuple[BriefLine, ...] = ()
    records: tuple[BriefRecord, ...] = ()
    dropped: tuple[str, ...] = ()
    ai_status: AiStatus = "ok"
    language: str = "en"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)


# ---- fixed templates ------------------------------------------------------------------------

def _f(r: BriefRecord, k: str, default: Any = "") -> Any:
    v = r.facts.get(k)
    return default if v is None else v


def _template(slot: Slot, recs: Sequence[BriefRecord], stop: StopFacts, lang: str) -> str:
    es = lang == "es"
    if slot == "meaning":
        parts: list[str] = []
        for r in recs:
            if r.kind == "fault_code":
                page = _f(r, "page", None)
                where = (f" (manual, {'pág.' if es else 'p.'} {page})" if page else " (manual)")
                parts.append(f"{_f(r, 'code')}: {_f(r, 'meaning')}{where}.")
            else:
                parts.append(f"La última vez ({_f(r, 'date')}): {_f(r, 'what')}." if es else
                             f"Last time ({_f(r, 'date')}): {_f(r, 'what')}.")
        return " ".join(parts)
    if slot == "fixes":
        bits = []
        for r in recs:
            n = int(_f(r, "times", 1))
            times = (f"{n} vez" if n == 1 else f"{n} veces") if es else (f"{n} time" if n == 1 else f"{n} times")
            bits.append(f"{_f(r, 'fix').rstrip('.')} ({times}, {'última' if es else 'last'} {_f(r, 'last')})")
        return ("Lo que lo arregló antes: " if es else "What fixed it before: ") + "; ".join(bits) + "."
    if slot == "part":
        used = next((r for r in recs if r.kind != "storeroom_item"), None)
        shelf = next((r for r in recs if r.kind == "storeroom_item"), None)
        cat = _f(used or shelf, "catalog") if (used or shelf) else ""
        qty = _f(used, "qty", 1) if used else 1
        if es:
            s = f"Pieza cambiada la última vez: {cat} x{qty}."
            if shelf is not None:
                s += (f" Ubicación {_f(shelf, 'bin')}" if _f(shelf, "bin") else " Ubicación no registrada")
                s += f", {_f(shelf, 'on_hand', 0)} en el almacén."
            else:
                s += " No está en el almacén registrado."
            return s
        s = f"Part swapped last time: {cat} x{qty}."
        if shelf is not None:
            s += (f" Bin {_f(shelf, 'bin')}" if _f(shelf, "bin") else " Bin not recorded")
            s += f", {_f(shelf, 'on_hand', 0)} on the shelf."
        else:
            s += " Not in the storeroom on file."
        return s
    if slot == "back_up":
        return str(_f(recs[0], "sentence"))
    return ""


SAFETY_EN = ("{machine} has a LOTO procedure on file ({n} energy sources): lock out and verify zero energy before "
             "hands-on work.")
SAFETY_ES = ("{machine} tiene un procedimiento de bloqueo y etiquetado (LOTO) registrado ({n} fuentes de energía): "
             "bloquee y verifique energía cero antes de trabajar con las manos en la máquina.")


def _safety(rec: BriefRecord, stop: StopFacts, lang: str) -> BriefLine:
    n = int(_f(rec, "energy_sources", 0))
    en = SAFETY_EN.format(machine=stop.machine or "This machine", n=n)
    if lang == "es":
        return BriefLine(slot="safety", text=SAFETY_ES.format(machine=stop.machine or "Esta máquina", n=n),
                         cites=(rec.ref,), origin="rules", source_text=en)
    return BriefLine(slot="safety", text=en, cites=(rec.ref,), origin="rules")


# ---- AI sentences ---------------------------------------------------------------------------

def _prompt(stop: StopFacts, labelled: list[tuple[str, BriefRecord]]) -> str:
    out = [f"Stop: {stop.title or '-'}", f"Machine: {stop.machine or 'not set'}",
           f"Fault code: {stop.fault_code or 'none'}", "Records:"]
    for label, r in labelled:
        facts = "; ".join(f"{k}={v}" for k, v in r.facts.items() if v not in (None, "", []))
        out.append(f"[{label}] slot={r.slot} kind={r.kind} title={r.title} | {facts}")
    return "\n".join(out)


def _record_text(r: BriefRecord) -> str:
    return " ".join([r.title, *(str(v) for v in r.facts.values() if v is not None)])


def _ai_lines(llm: LLMClient, stop: StopFacts, records: Sequence[BriefRecord], lang: str,
              ) -> tuple[dict[Slot, BriefLine], list[str], Optional[str], Usage, AiStatus]:
    labelled = [(f"R{i + 1}", r) for i, r in enumerate(r for r in records if r.slot in AI_SLOTS)]
    known = {label: r for label, r in labelled}
    system = SYSTEM_PROMPT.format(language=LANGUAGE_NAMES[lang])
    msg = Message(role="user", text=_prompt(stop, labelled))
    usage, model, data = Usage(), None, None
    try:
        for _ in range(2):                    # one retry on a malformed reply
            resp = llm.complete([msg], system=system, max_tokens=MAX_TOKENS, temperature=0.0)
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            data = parse_json(resp.text, "lines")
            if data is not None:
                break
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning("job_brief_llm_failed", extra={"error_class": type(exc).__name__})
        return {}, [], model, usage, "failed"
    if data is None:
        return {}, ["The AI reply was not valid JSON twice."], model, usage, "failed"
    kept: dict[Slot, BriefLine] = {}
    dropped: list[str] = []
    for raw in data["lines"][:MAX_LINES * 2]:
        if not isinstance(raw, dict):
            continue
        slot, text = raw.get("slot"), clean(raw.get("text"), MAX_LINE)
        if slot not in AI_SLOTS or not text:
            dropped.append(f"{str(slot)[:20]}: not a brief line")
            continue
        why = unsafe(text)
        if why:
            dropped.append(f"{slot}: {why}")
            continue
        cites: list[BriefRecord] = []
        for c in raw.get("cites") if isinstance(raw.get("cites"), list) else []:
            r = known.get(c.strip().strip("[]").upper()) if isinstance(c, str) else None
            if r is not None and r.slot == slot and r not in cites:
                cites.append(r)
        if not cites:
            dropped.append(f"{slot}: cites no record it was given for this slot")
            continue
        bad = invented_codes(text, [_record_text(r) for r in cites] + [stop.fault_code or "", stop.machine or ""])
        if bad:
            dropped.append(f"{slot}: names {', '.join(bad[:3])}, which is not in the cited records")
            continue
        if slot not in kept:
            kept[slot] = BriefLine(slot=slot, text=text, cites=tuple(r.ref for r in cites), origin="ai")
    return kept, dropped, model, usage, "ok"


# ---- feature --------------------------------------------------------------------------------

def write_brief(llm: Optional[LLMClient], stop: StopFacts, records: Sequence[BriefRecord],
                language: Optional[str] = None) -> BriefResult:
    """At most five lines, one per slot with records, each citing only the records it was given."""
    lang = normalize_language(language)
    recs = tuple(r for r in records if r.slot in SLOTS)
    if not recs:
        msg = ("Todavía no hay registros de esta falla en esta máquina." if lang == "es"
               else "No past record for this fault on this machine yet.")
        return BriefResult(ai_status="no_records", language=lang, message=msg)
    by_slot: dict[Slot, list[BriefRecord]] = {}
    for r in recs:
        by_slot.setdefault(r.slot, []).append(r)
    ai: dict[Slot, BriefLine] = {}
    dropped: list[str] = []
    model, usage = None, Usage()
    status: AiStatus = "not_configured"
    message: Optional[str] = None
    if any(s in by_slot for s in AI_SLOTS):
        if llm is None:
            message = ("Sin proveedor de IA: las líneas se escriben con plantillas fijas." if lang == "es"
                       else "No AI provider: lines are written from the records by fixed templates.")
        else:
            ai, dropped, model, usage, status = _ai_lines(llm, stop, recs, lang)
            if status == "failed":
                message = ("La IA no respondió: las líneas se escriben con plantillas fijas." if lang == "es"
                           else "The AI did not answer: lines are written from the records by fixed templates.")
    else:
        status = "ok"
    lines: list[BriefLine] = []
    for slot in SLOTS:
        rs = by_slot.get(slot)
        if not rs:
            continue                           # no record, no line
        if slot == "safety":
            lines.append(_safety(rs[0], stop, lang))
        elif slot in ai:
            lines.append(ai[slot])
        else:
            lines.append(BriefLine(slot=slot, text=clean(_template(slot, rs, stop, lang), MAX_LINE * 2),
                                   cites=tuple(r.ref for r in rs), origin="rules"))
    return BriefResult(lines=tuple(lines[:MAX_LINES]), records=recs, dropped=tuple(dropped), ai_status=status,
                       language=lang, message=message, model=model, usage=usage)


__all__ = ["AI_SLOTS", "FEATURE", "LABEL", "MAX_LINES", "SLOT_LABELS", "SYSTEM_PROMPT", "BriefLine", "BriefResult",
           "write_brief"]
