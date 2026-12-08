"""Auto-match Copia objects to our machines by name. A fixed rule proposes; a person confirms.

Names are compared after folding case and dropping punctuation ("Filler-3 PLC" == "filler 3 plc").
Score 1.0: equal folded names. 0.8: one folded name contains the other (at least 4 characters).
0.6+: shared words (Jaccard over words, at least 0.6). A proposal is made only when exactly one machine
has the best score, so an ambiguous name is left for the person to pick.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence
from uuid import UUID

from .models import CopiaObject

MIN_SCORE = 0.6
_WORD = re.compile(r"[a-z0-9]+")
_NOISE = {"plc", "controller", "ctrl", "the", "line", "project", "backup"}


@dataclass(frozen=True)
class MachineName:
    id: UUID
    name: str


@dataclass(frozen=True)
class MatchProposal:
    object_ref: str
    machine_id: UUID
    machine_name: str
    score: float
    reason: str


def _words(name: str) -> list[str]:
    return _WORD.findall(name.lower())


def _fold(name: str) -> str:
    return "".join(_words(name))


def score(a: str, b: str) -> tuple[float, str]:
    fa, fb = _fold(a), _fold(b)
    if not fa or not fb:
        return 0.0, ""
    if fa == fb:
        return 1.0, "same name"
    short, long_ = sorted((fa, fb), key=len)
    if len(short) >= 4 and short in long_:
        return 0.8, "one name contains the other"
    wa = {w for w in _words(a) if w not in _NOISE}
    wb = {w for w in _words(b) if w not in _NOISE}
    if wa and wb:
        j = len(wa & wb) / len(wa | wb)
        if j >= MIN_SCORE:
            return round(j, 2), "shared words"
    return 0.0, ""


def _names(obj: CopiaObject) -> list[str]:
    extra = [obj.detail.get("name_in_project"), obj.detail.get("project")]
    return [obj.name, *[x for x in extra if isinstance(x, str) and x]]


def propose(objects: Iterable[CopiaObject], machines: Sequence[MachineName]) -> list[MatchProposal]:
    """One proposal per object whose best machine is unique and scores at least MIN_SCORE."""
    out: list[MatchProposal] = []
    for obj in objects:
        best: list[tuple[float, str, MachineName]] = []
        for m in machines:
            s, why = max((score(n, m.name) for n in _names(obj)), key=lambda x: x[0])
            if s < MIN_SCORE:
                continue
            if not best or s > best[0][0]:
                best = [(s, why, m)]
            elif s == best[0][0]:
                best.append((s, why, m))
        if len(best) == 1:
            s, why, m = best[0]
            out.append(MatchProposal(obj.ref, m.id, m.name, s, why))
    return out


def best_for(obj: CopiaObject, machines: Sequence[MachineName]) -> Optional[MatchProposal]:
    got = propose([obj], machines)
    return got[0] if got else None


__all__ = ["MIN_SCORE", "MachineName", "MatchProposal", "best_for", "propose", "score"]
