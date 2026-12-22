"""Plant map (brief 316): what one line is coloured, from what its machines report. Fixed rules, no model, read-only.

* A line shows its worst machine: faulted, else stopped, else running, else idle. No machine reporting: no data.
* OEE bands: 85 % and above is the "world class" figure of S. Nakajima, Introduction to TPM (1988); under 60 % is
  what OEE practice calls low (Vorne, oee.com, "World-Class OEE"). The band is a reading aid, never a verdict.
"""
from __future__ import annotations

from typing import Iterable, Optional

ORDER = ("faulted", "stopped", "running", "idle")
STATE_RULE = "A line shows its worst machine: faulted, then stopped, then running, then idle. No machine reporting: no data."
OEE_HIGH, OEE_LOW = 0.85, 0.60
OEE_SOURCE = "OEE bands: 85 % world class (Nakajima, Introduction to TPM, 1988); under 60 % low (Vorne, oee.com)."


def line_state(machine_states: Iterable[str]) -> str:
    seen = set(machine_states)
    return next((s for s in ORDER if s in seen), "unknown")


def oee_band(oee: Optional[float]) -> str:
    """``oee`` is a ratio 0..1."""
    if oee is None:
        return "none"
    return "high" if oee >= OEE_HIGH else "low" if oee < OEE_LOW else "middle"


__all__ = ["OEE_HIGH", "OEE_LOW", "OEE_SOURCE", "ORDER", "STATE_RULE", "line_state", "oee_band"]
