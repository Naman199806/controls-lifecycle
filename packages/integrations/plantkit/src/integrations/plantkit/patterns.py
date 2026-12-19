"""Bulk-map tags by name pattern: "every tag called *State under a machine folder is that machine's run signal".

A rule is a glob over the tag's path (`*/Filler*/State`, case-insensitive; `*` stays inside one folder, `**` crosses
folders) and the role it gives. The machine is the folder that holds the tag (`Plant/Line1/Filler`), so one rule maps a whole line. The result is
a PROPOSAL: a person confirms it in the wizard before anything is saved.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

from .errors import PatternInvalid
from .models import Tag

ROLES = ("run_state", "good_count", "reject_count", "fault_code", "speed")
MAX_PATTERN = 200


@dataclass(frozen=True, slots=True)
class Rule:
    pattern: str
    role: str


@dataclass(frozen=True, slots=True)
class Proposal:
    address: str
    path: str
    role: str
    machine: str            # the folder holding the tag, e.g. "Plant/Line1/Filler" (unique per machine)
    machine_name: str       # its last segment, e.g. "Filler"
    rule: str


def compile_glob(pattern: str) -> Callable[[str], bool]:
    """A matcher for the glob. Done with a table, not a regex, so work is bounded by pattern x text length."""
    p = pattern.strip().lower()
    if not p or len(p) > MAX_PATTERN:
        raise PatternInvalid("Give a pattern of 1 to 200 characters.", details={"pattern": pattern[:50]})
    tok: list[str] = []
    i = 0
    while i < len(p):
        if p.startswith("**", i):
            tok.append("**"); i += 2
        else:
            tok.append(p[i]); i += 1

    def match(text: str) -> bool:
        t = text[:500].lower()
        prev = [True] + [False] * len(t)
        for k in tok:
            cur = [False] * (len(t) + 1)
            if k in ("*", "**"):
                cur[0] = prev[0]
                for j in range(1, len(t) + 1):
                    cur[j] = prev[j] or (cur[j - 1] and (k == "**" or t[j - 1] != "/"))
            else:
                for j in range(1, len(t) + 1):
                    cur[j] = prev[j - 1] and ((t[j - 1] != "/") if k == "?" else t[j - 1] == k)
            prev = cur
        return prev[len(t)]

    return match


def _machine(path: str) -> Optional[str]:
    parts = path.split("/")
    return "/".join(parts[:-1]) if len(parts) > 1 else None


def bulk_map(tags: Iterable[Tag], rules: Iterable[Rule]) -> tuple[list[Proposal], list[str]]:
    """Returns (proposals, problems). First matching rule wins per tag. A machine gets each role at most once;
    a second tag for the same machine and role is left out and named in `problems`."""
    compiled = []
    for r in rules:
        if r.role not in ROLES:
            raise PatternInvalid(f"Unknown role {r.role!r}.", details={"role": r.role})
        compiled.append((r, compile_glob(r.pattern)))
    taken: dict[tuple[str, str], str] = {}
    out: list[Proposal] = []
    problems: list[str] = []
    for t in tags:
        for r, rx in compiled:
            if not rx(t.path):
                continue
            m = _machine(t.path)
            if not m:
                problems.append(f"{t.path}: no machine folder to take the name from.")
                break
            key = (m.lower(), r.role)
            if key in taken:
                problems.append(f"{t.path}: {m} already has a {r.role} signal ({taken[key]}). Narrow the pattern.")
                break
            taken[key] = t.path
            out.append(Proposal(t.address, t.path, r.role, m, m.rsplit("/", 1)[-1], r.pattern))
            break
    return out, problems


__all__ = ["Proposal", "ROLES", "Rule", "bulk_map", "compile_glob"]
