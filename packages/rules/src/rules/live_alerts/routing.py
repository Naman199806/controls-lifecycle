"""Who gets an alert (brief 290, point 2): by department and shift, never someone off shift. Deterministic.

Maintenance gets faults, production gets rate, quality gets rejects. A person is a candidate when their department
matches and they are on shift now. People with no shift set are treated as on shift (a person with no calendar is never
silently dropped). No one on shift in the department: the line owner's department head is NOT woken at night; the
alert waits for the next shift's person and shows as "nobody on shift" on the line page.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from .model import Candidate


@dataclass(frozen=True)
class Person:
    user_id: str
    name: str
    department: Optional[str]            # department key from the people tree
    shift: Optional[str] = None          # None = all shifts
    on_leave: bool = False


def on_shift(p: Person, current_shift: Optional[str]) -> bool:
    if p.on_leave:
        return False
    if current_shift is None:            # between shifts: only people with no fixed shift
        return p.shift is None
    return p.shift is None or p.shift == current_shift


def recipients(c: Candidate, people: Sequence[Person], current_shift: Optional[str]) -> list[Person]:
    return sorted((p for p in people if p.department == c.department and on_shift(p, current_shift)),
                  key=lambda p: p.user_id)
