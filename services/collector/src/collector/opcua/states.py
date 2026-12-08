"""Machine-state rule table: a raw value read from a state tag -> running | stopped | faulted | idle.

Deterministic and configured per tag (`running = [1]`, `faulted = [3, 4]`, `stopped = ["STOP"]` ...).
Numbers match numerically (3, 3.0 and "3" are the same code); strings match ignoring case and surrounding
space; booleans match only booleans. A value no rule names is `None`: the collector logs it and keeps the
previous state. Without a table, DEFAULT_RULE reads booleans (true = running) and the state names.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional

STATES = ("running", "stopped", "faulted", "idle")


def _key(v: Any) -> Optional[tuple[str, Any]]:
    if v is None:
        return None
    if isinstance(v, bool):
        return ("b", v)
    if isinstance(v, (int, float)):
        return ("n", float(v)) if math.isfinite(v) else None
    s = str(v).strip()
    try:
        f = float(s)
        if math.isfinite(f):
            return ("n", f)
    except ValueError:
        pass
    return ("s", s.casefold()) if s else None


@dataclass(frozen=True)
class StateRule:
    running: tuple = ()
    stopped: tuple = ()
    faulted: tuple = ()
    idle: tuple = ()

    def __post_init__(self) -> None:
        seen: dict = {}
        for state in STATES:
            for v in getattr(self, state):
                k = _key(v)
                if k is None:
                    raise ValueError(f"state value {v!r} for {state} is not a number, text or boolean")
                if k in seen and seen[k] != state:
                    raise ValueError(f"value {v!r} maps to more than one state ({seen[k]}, {state})")
                seen[k] = state
        object.__setattr__(self, "_table", seen)

    def classify(self, value: Any) -> Optional[str]:
        k = _key(value)
        return None if k is None else self._table.get(k)  # type: ignore[attr-defined]


DEFAULT_RULE = StateRule(running=(True, "running"), stopped=(False, "stopped"), faulted=("faulted",),
                         idle=("idle",))

__all__ = ["DEFAULT_RULE", "STATES", "StateRule"]
