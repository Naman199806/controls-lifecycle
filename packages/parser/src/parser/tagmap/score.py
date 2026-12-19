"""Precision and recall of suggestions against known answers (used by the tests and reported in the PR).

A role counts as a *prediction* when the suggester proposes a best candidate for it; it is a *hit* when that
candidate is the expected tag. Precision = hits / predictions, recall = hits / expected roles.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from parser.tagmap.model import MappingSuggestions


@dataclass
class Score:
    expected: int = 0
    predicted: int = 0
    hits: int = 0
    wrong: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)

    @property
    def precision(self) -> float:
        return self.hits / self.predicted if self.predicted else 1.0

    @property
    def recall(self) -> float:
        return self.hits / self.expected if self.expected else 1.0


def evaluate(s: MappingSuggestions, expected: dict[str, dict[str, str]]) -> Score:
    """`expected` is {machine: {role: tag}}; machines absent from it are ignored."""
    out = Score()
    for m in s.machines:
        exp = expected.get(m.machine)
        if exp is None:
            continue
        for role, tag in exp.items():
            out.expected += 1
            best = m.best(role)
            if best is None:
                out.missed.append(f"{m.machine}.{role}")
                continue
            out.predicted += 1
            if best.tag == tag:
                out.hits += 1
            else:
                out.wrong.append(f"{m.machine}.{role}: {best.tag} (expected {tag})")
        for role in m.roles:
            if role not in exp:
                out.predicted += 1
                out.wrong.append(f"{m.machine}.{role}: {m.best(role).tag} (nothing expected)")
    return out
