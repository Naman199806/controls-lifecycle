"""Match MES rows to machines (by name or external id) and lines (by name). Deterministic.

Machine, in order: exact name; external id ignoring case and punctuation ("cap-press-01" ==
"CAP PRESS 01"); name ignoring case, punctuation and leading zeros; then the single machine whose
name shares at least `threshold` of its word/number tokens (Jaccard). Ties are never guessed.
A matched machine sets the line. Without a machine, the line is matched by name.

Names in any script (brief 163): names are compared Unicode-normalised (NFKC) and case-folded, so Greek,
Cyrillic, German or Turkish names match like Latin ones ("ΞΗΡΑΝΤΗΡΙΟ" == "Ξηραντήριο", "STRASSE" ==
"Straße", "KIRICI" == "Kırıcı"). Accents (and the Turkish dotless i) count only when two machines differ by
them alone: the accent-keeping key is tried first, then the accent-free one, and a tie is never guessed.

No LLM, no randomness: same inputs, same matches, whatever the candidate order.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Literal, Optional

DEFAULT_THRESHOLD = 0.75

Method = Literal["exact", "external_id", "normalized", "token", "line"]

_TOKEN = re.compile(r"[^\W\d_]+|\d+")
_UNACCENT = {"ı": "i"}          # Turkish dotless i: upper case "I" folds to "i", so the accent-free key does too


@dataclass(frozen=True)
class MachineRef:
    id: str
    name: str
    external_id: Optional[str]
    line_id: str


@dataclass(frozen=True)
class LineRef:
    id: str
    name: str


@dataclass(frozen=True)
class MesMatch:
    machine_id: Optional[str]
    line_id: Optional[str]
    method: Optional[Method]
    reason: str

    @property
    def matched(self) -> bool:
        return self.machine_id is not None or self.line_id is not None


def _fold(name: str, accents: bool) -> str:
    t = unicodedata.normalize("NFKC", name or "").casefold()
    if accents:
        return unicodedata.normalize("NFC", t)
    t = "".join(c for c in unicodedata.normalize("NFD", t) if not unicodedata.combining(c))
    return "".join(_UNACCENT.get(c, c) for c in t)


def tokens(name: str, *, accents: bool = False) -> tuple[str, ...]:
    """Case-folded word and number tokens in any script; numbers lose leading zeros ("01" -> "1").
    Accents are dropped unless `accents`."""
    return tuple(str(int(t)) if t.isdigit() else t for t in _TOKEN.findall(_fold(name, accents)))


def name_key(name: str, *, accents: bool = False, words: bool = False) -> str:
    """A name ignoring case, spacing, punctuation and leading zeros (and accents, unless `accents`). With `words`,
    word boundaries count ("Case Packer" is not "CASEPACKER")."""
    return (" " if words else "").join(tokens(name, accents=accents))


def normalised(name: str) -> str:
    return name_key(name)


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


class MesMatcher:
    """Index machines and lines once, then match many rows."""

    def __init__(self, machines: Iterable[MachineRef], lines: Iterable[LineRef],
                 threshold: float = DEFAULT_THRESHOLD):
        if not 0 < threshold <= 1:
            raise ValueError("threshold must be in (0, 1]")
        self.threshold = threshold
        ms = sorted(machines, key=lambda m: m.id)
        self._line_of = {m.id: m.line_id for m in ms}
        self._exact: dict[str, list[str]] = {}
        self._ext: dict[str, list[str]] = {}
        self._accented: dict[str, list[str]] = {}
        self._norm: dict[str, list[str]] = {}
        self._tokens: list[tuple[str, frozenset[str]]] = []
        for m in ms:
            self._exact.setdefault(m.name.strip(), []).append(m.id)
            if m.external_id and normalised(m.external_id):
                self._ext.setdefault(normalised(m.external_id), []).append(m.id)
            if name_key(m.name, accents=True):
                self._accented.setdefault(name_key(m.name, accents=True), []).append(m.id)
            if normalised(m.name):
                self._norm.setdefault(normalised(m.name), []).append(m.id)
            self._tokens.append((m.id, frozenset(tokens(m.name))))
        self._lines: dict[str, list[str]] = {}
        for ln in sorted(lines, key=lambda x: x.id):
            self._lines.setdefault(normalised(ln.name), []).append(ln.id)

    def _by_name(self, ref: str) -> list[str]:
        """Accent-keeping key first (so "Pressé" and "Presse" stay apart), then the accent-free one."""
        hits = self._accented.get(name_key(ref, accents=True), []) if name_key(ref, accents=True) else []
        if hits:
            return hits
        return self._norm.get(normalised(ref), []) if normalised(ref) else []

    def _machine(self, ref: str) -> tuple[Optional[str], Optional[Method], str]:
        for method, hits in (("exact", self._exact.get(ref.strip(), [])),
                             ("external_id", self._ext.get(normalised(ref), []) if normalised(ref) else []),
                             ("normalized", self._by_name(ref))):
            if len(hits) > 1:
                return None, None, f"machine {ref!r} matches {len(hits)} machines"
            if len(hits) == 1:
                how = {"exact": "a machine name exactly", "external_id": "a machine's external id",
                       "normalized": "a machine name ignoring case and punctuation"}[method]
                return hits[0], method, f"machine {ref!r} matches {how}"  # type: ignore[return-value]
        want = frozenset(tokens(ref))
        scored = sorted(((_jaccard(want, toks), mid) for mid, toks in self._tokens), reverse=True)
        if not scored or scored[0][0] < self.threshold:
            best = scored[0][0] if scored else 0.0
            return None, None, f"no machine close to {ref!r} (best token score {best:.2f})"
        if len(scored) > 1 and scored[1][0] == scored[0][0]:
            return None, None, f"machine {ref!r} is equally close to more than one machine"
        score, mid = scored[0]
        return mid, "token", f"machine {ref!r} shares {score:.0%} of its name tokens with a machine"

    def _line(self, ref: str) -> tuple[Optional[str], str]:
        hits = self._lines.get(normalised(ref), []) if normalised(ref) else []
        if len(hits) == 1:
            return hits[0], f"line {ref!r} matches a line name"
        if len(hits) > 1:
            return None, f"line {ref!r} matches {len(hits)} lines"
        return None, f"no line named {ref!r}"

    def match(self, machine_ref: Optional[str], line_ref: Optional[str]) -> MesMatch:
        reasons: list[str] = []
        if machine_ref:
            mid, method, why = self._machine(machine_ref)
            reasons.append(why)
            if mid is not None:
                line_id = self._line_of[mid]
                if line_ref:
                    named, _ = self._line(line_ref)
                    if named != line_id:
                        reasons.append(f"the machine is not on line {line_ref!r}; using the machine's own line")
                return MesMatch(mid, line_id, method, "; ".join(reasons))
        if line_ref:
            lid, why = self._line(line_ref)
            reasons.append(why)
            if lid is not None:
                return MesMatch(None, lid, "line", "; ".join(reasons))
        return MesMatch(None, None, None, "; ".join(reasons) or "no machine or line reference")


__all__ = ["DEFAULT_THRESHOLD", "LineRef", "MachineRef", "MesMatch", "MesMatcher", "name_key", "normalised",
           "tokens"]
