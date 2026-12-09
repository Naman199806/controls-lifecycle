"""Match free-text machine names from a CMMS ("Rbt 4", "ROBOT-04", "robot four") to the line's machines.

Fixed rules, no AI:

1. Normalise: lower case, letters and digits split ("Rbt4" -> "rbt 4"), number words to digits ("four" -> 4),
   leading zeros dropped ("04" -> 4), shop-floor abbreviations expanded (``ABBREVIATIONS``: "rbt" -> robot,
   "conv" -> conveyor, ...), filler words dropped (``STOP_WORDS``). "Rbt 4", "ROBOT-04", "Robot #4" and
   "robot four" all become "robot 4".
2. A confirmed alias (a person said "Rbt 4 cell" is Robot 4) wins: score 1, status ``alias``.
3. Otherwise each machine gets a score in [0, 1]: 1 when the normalised names are equal; 0 when both carry
   numbers and the numbers differ (Robot 4 is never Robot 5); else the mean of the token overlap (Jaccard)
   and the character similarity of the normalised names, capped at 0.6 when only one side has a number.
4. Score >= ``AUTO_SCORE`` with a single best machine: applied automatically and listed (``auto``).
   ``REVIEW_SCORE`` <= score, or a tie: one short review list with the best candidates (``review``).
   Below: ``none`` (still in the review list, with no candidate).

Pure and deterministic: inputs are sorted before scoring, so the same names give the same matches.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Iterable, Mapping, Optional, Sequence

from .normalise import NUMBER_WORDS

AUTO_SCORE = 0.9
REVIEW_SCORE = 0.5
MAX_CANDIDATES = 3

ABBREVIATIONS: dict[str, str] = {
    "rbt": "robot", "rob": "robot", "robo": "robot", "bot": "robot", "rbot": "robot",
    "conv": "conveyor", "conveyr": "conveyor", "convyr": "conveyor", "cnv": "conveyor", "cvyr": "conveyor",
    "flr": "filler", "fill": "filler", "fillr": "filler",
    "cpr": "capper", "cap": "capper", "capr": "capper",
    "pkr": "packer", "pack": "packer",
    "plt": "palletizer", "pal": "palletizer", "palletiser": "palletizer", "pallet": "palletizer",
    "wrp": "wrapper", "wrap": "wrapper",
    "lbl": "labeler", "lblr": "labeler", "labeller": "labeler", "label": "labeler",
    "stn": "station", "sta": "station",
    "wld": "welder", "weld": "welder",
    "prs": "press",
    "cmp": "compressor", "comp": "compressor",
    "mixr": "mixer", "mix": "mixer",
    "ovn": "oven",
}
STOP_WORDS = frozenset({"the", "no", "nr", "num", "number", "of", "and", "a"})
_TOKEN = re.compile(r"[a-z]+|\d+")


def normalise_machine_name(name: str) -> str:
    out = []
    for tok in _TOKEN.findall((name or "").lower()):
        if tok.isdigit():
            out.append(str(int(tok)))
            continue
        tok = ABBREVIATIONS.get(tok, tok)
        if tok in NUMBER_WORDS:
            out.append(str(NUMBER_WORDS[tok]))
        elif tok not in STOP_WORDS:
            out.append(tok)
    return " ".join(out)


@dataclass(frozen=True)
class MachineRef:
    id: str
    name: str


@dataclass(frozen=True)
class Candidate:
    machine_id: str
    machine: str
    score: float


@dataclass(frozen=True)
class NameMatch:
    raw: str                            # as typed in the CMMS
    normalised: str
    status: str                         # alias | auto | review | none
    machine_id: Optional[str]           # set for alias / auto only
    machine: Optional[str]
    score: float
    candidates: tuple[Candidate, ...]   # best first (review / none: what a person picks from)
    rows: int = 0                       # work orders naming it
    impact_minutes: int = 0             # their downtime: biggest first in the review list

    @property
    def applied(self) -> bool:
        return self.status in ("alias", "auto")


def name_score(a: str, b: str) -> float:
    """Similarity of two normalised names (rule 3)."""
    if a == b:
        return 1.0
    ta, tb = a.split(), b.split()
    na, nb = {t for t in ta if t.isdigit()}, {t for t in tb if t.isdigit()}
    if na and nb and na != nb:
        return 0.0
    sa, sb = set(ta), set(tb)
    jac = len(sa & sb) / len(sa | sb) if sa | sb else 0.0
    score = (jac + SequenceMatcher(None, a, b).ratio()) / 2
    if bool(na) != bool(nb):
        score = min(score, 0.6)
    return round(score, 3)


def match_machine_names(names: Iterable[str], machines: Sequence[MachineRef], *,
                        aliases: Mapping[str, str] | None = None, rows: Mapping[str, int] | None = None,
                        impact_minutes: Mapping[str, int] | None = None) -> list[NameMatch]:
    """One ``NameMatch`` per distinct raw name, in name order.

    ``aliases``: normalised raw name -> machine id, as confirmed by a person (``normalise_machine_name``
    of the raw text). Aliases to machines not in ``machines`` are ignored.
    """
    ms = sorted(machines, key=lambda m: (m.name, m.id))
    by_id = {m.id: m for m in ms}
    norm = [(m, normalise_machine_name(m.name)) for m in ms]
    alias = {k: v for k, v in (aliases or {}).items() if v in by_id}
    out = []
    for raw in sorted({n for n in names if n and n.strip()}):
        key = normalise_machine_name(raw)
        n_rows, mins = (rows or {}).get(raw, 0), (impact_minutes or {}).get(raw, 0)
        if key in alias:
            m = by_id[alias[key]]
            out.append(NameMatch(raw, key, "alias", m.id, m.name, 1.0, (Candidate(m.id, m.name, 1.0),), n_rows, mins))
            continue
        scored = sorted(((name_score(key, mk), m) for m, mk in norm), key=lambda x: (-x[0], x[1].name, x[1].id))
        cands = tuple(Candidate(m.id, m.name, s) for s, m in scored[:MAX_CANDIDATES] if s >= REVIEW_SCORE)
        best = scored[0][0] if scored else 0.0
        tie = len(scored) > 1 and scored[1][0] == best
        if best >= AUTO_SCORE and not tie:
            m = scored[0][1]
            out.append(NameMatch(raw, key, "auto", m.id, m.name, best, cands, n_rows, mins))
        else:
            out.append(NameMatch(raw, key, "review" if cands else "none", None, None, best, cands, n_rows, mins))
    return out


def review_list(matches: Iterable[NameMatch], limit: int = 25) -> list[NameMatch]:
    """The names a person must settle, biggest impact first (downtime, then rows, then name)."""
    todo = [m for m in matches if not m.applied]
    return sorted(todo, key=lambda m: (-m.impact_minutes, -m.rows, m.raw))[:limit]


__all__ = ["ABBREVIATIONS", "AUTO_SCORE", "Candidate", "MachineRef", "NameMatch", "REVIEW_SCORE", "STOP_WORDS",
           "match_machine_names", "name_score", "normalise_machine_name", "review_list"]
