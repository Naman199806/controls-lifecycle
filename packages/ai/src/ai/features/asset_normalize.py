"""Messy asset-register text -> proposed manufacturer, model and category (brief 64).

For rows the deterministic mapper (parser.assets.plan_assets) could not resolve, e.g.
"ATLAS GA37 COMP #2", the model proposes a full vendor name, a model and a taxonomy category, with a
confidence. The input text is kept as the evidence. Proposals go to the review queue; nothing is
applied until a person accepts it. AI never says a part is compatible or safe to install.

Deterministic post-checks: vendor names are canonicalised with the parser's alias table (unknown
names are kept but flagged), the model must appear in the source text (else confidence <= 0.4), the
category must be a taxonomy key (else 'other', confidence <= 0.4), and any compatibility talk in
the notes is removed. Batched and capped; every call's usage is returned for llm_call_log.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Optional

from parser.assets import MACHINE_CATEGORIES, canonical_manufacturer
from pydantic import BaseModel, Field

from ai.core.llm import LLMClient, Message
from ai.core.structured import StructuredOutputError, complete_json

FEATURE = "asset_normalize"
MAX_ITEMS = 200            # per import; the rest stay unmatched for a person
BATCH_SIZE = 20
MAX_TEXT = 300             # characters of source text per asset sent to the model
LOW = 0.4

SYSTEM_PROMPT = """You normalise rows from a plant's maintenance asset register (CMMS equipment list).
For each item you get an id and the raw text of the row. Propose:
- manufacturer: the full company name (e.g. "Atlas Copco", "Rockwell Automation", "FANUC"), or null;
- model: the model designation exactly as it appears in the text, or null if none appears;
- category: one of the category keys listed below, or "other";
- confidence: 0..1, how sure you are of the whole proposal;
- notes: a short reason, or null.
Use only what the text supports. Never invent a model that is not in the text.
Never say whether anything is compatible, interchangeable or safe to install: you only describe.
Category keys: """ + ", ".join(MACHINE_CATEGORIES)


@dataclass(frozen=True)
class AssetText:
    key: str                 # the asset's external id (unique in the batch)
    text: str                # the raw row text (description | manufacturer | model | category)


@dataclass(frozen=True)
class AssetProposal:
    key: str
    manufacturer: Optional[str]
    model: Optional[str]
    category: str
    confidence: float
    evidence: str            # the input text the proposal is based on
    notes: Optional[str] = None
    warnings: tuple[str, ...] = ()

    def payload(self) -> dict:
        return {"manufacturer": self.manufacturer, "model": self.model, "category": self.category,
                "confidence": self.confidence, "notes": self.notes, "warnings": list(self.warnings)}


@dataclass(frozen=True)
class CallRecord:
    """Usage of one model call (both attempts when it was repaired). No prompt or reply text."""
    feature: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int


@dataclass
class NormalizeResult:
    proposals: list[AssetProposal] = field(default_factory=list)
    calls: list[CallRecord] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)      # over the cap: not sent
    failed: list[str] = field(default_factory=list)       # the batch's reply was invalid twice
    unanswered: list[str] = field(default_factory=list)   # sent, but the reply had no item for it


class _Item(BaseModel):
    key: str
    manufacturer: Optional[str] = None
    model: Optional[str] = None
    category: Optional[str] = None
    confidence: float = 0.0
    notes: Optional[str] = None


class _Reply(BaseModel):
    items: list[_Item] = Field(default_factory=list)


_COMPAT = re.compile(r"compatib|interchang|safe to install|drop-in|replacement for|can replace", re.I)


def _fold(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


def _postcheck(it: _Item, evidence: str) -> AssetProposal:
    warnings: list[str] = []
    conf = min(1.0, max(0.0, float(it.confidence)))
    mfr = (it.manufacturer or "").strip() or None
    if mfr:
        canon = canonical_manufacturer(mfr)
        if canon:
            mfr = canon
        else:
            warnings.append(f"manufacturer {mfr!r} is not a known vendor name; check it")
            conf = min(conf, 0.6)
    model = (it.model or "").strip() or None
    if model and _fold(model) not in _fold(evidence):
        warnings.append(f"model {model!r} is not in the source text")
        conf = min(conf, LOW)
    cat = (it.category or "").strip()
    if cat not in MACHINE_CATEGORIES:
        if cat:
            warnings.append(f"category {cat!r} is not in the taxonomy; set to other")
        cat = "other"
    if cat == "other" or (mfr is None and model is None):
        conf = min(conf, LOW)
    notes = (it.notes or "").strip()[:300] or None
    if notes and _COMPAT.search(notes):
        warnings.append("a compatibility statement was removed from the notes")
        notes = None
    return AssetProposal(key=it.key, manufacturer=mfr, model=model, category=cat, confidence=round(conf, 3),
                         evidence=evidence, notes=notes, warnings=tuple(warnings))


def normalize_assets(llm: LLMClient, items: list[AssetText], *, batch_size: int = BATCH_SIZE,
                     max_items: int = MAX_ITEMS) -> NormalizeResult:
    """Propose manufacturer, model and category for up to `max_items` messy rows, in batches."""
    res = NormalizeResult()
    sent, res.skipped = items[:max_items], [i.key for i in items[max_items:]]
    for start in range(0, len(sent), max(1, batch_size)):
        batch = sent[start:start + max(1, batch_size)]
        evidence = {i.key: i.text[:MAX_TEXT] for i in batch}
        msg = Message("user", "Normalise these asset-register rows:\n"
                      + json.dumps([{"key": k, "text": t} for k, t in evidence.items()], ensure_ascii=False))
        t0 = time.perf_counter()
        try:
            reply, resp = complete_json(llm, [msg], _Reply, system=SYSTEM_PROMPT, max_tokens=4096)
        except StructuredOutputError as err:
            ms = int((time.perf_counter() - t0) * 1000)
            rs = err.responses
            res.calls.append(CallRecord(FEATURE, (rs[-1].model if rs else "") or "unknown",
                                        sum(r.usage.input_tokens for r in rs),
                                        sum(r.usage.output_tokens for r in rs), ms))
            res.failed.extend(evidence)
            continue
        ms = int((time.perf_counter() - t0) * 1000)
        res.calls.append(CallRecord(FEATURE, resp.model or "unknown", resp.usage.input_tokens,
                                    resp.usage.output_tokens, ms))
        answered = set()
        for it in reply.items:
            if it.key in evidence and it.key not in answered:
                answered.add(it.key)
                res.proposals.append(_postcheck(it, evidence[it.key]))
        res.unanswered.extend(k for k in evidence if k not in answered)
    return res


__all__ = ["BATCH_SIZE", "FEATURE", "MAX_ITEMS", "AssetProposal", "AssetText", "CallRecord", "NormalizeResult",
           "normalize_assets"]
