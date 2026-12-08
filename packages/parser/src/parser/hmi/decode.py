"""Alarm word decoding: the newest value of a mapped alarm tag + the alarm map -> raised / cleared alarms.

Deterministic. Per tag the decoder keeps the set of active alarm numbers:
  * ``bit`` alarms on a word / INT / DINT: bit N of the integer value (two's complement, so a negative
    DINT has bit 31 set); on a boolean tag (bit None) the value itself.
  * ``value`` alarms: active while the tag equals the trigger value (numbers compare numerically).
  * ``digital`` alarms: InputTrue (default) is active on true, InputFalse on false.
  * ``analog`` alarms are not decoded here (they need limits; the HMI / OPC UA server reports them).
The first reading of a tag raises every alarm already active. A value that is not a number or boolean
changes nothing.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Iterable, Optional

from .model import AlarmDef


def _int(v: Any) -> Optional[int]:
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return v
    if isinstance(v, float) and math.isfinite(v) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        try:
            f = float(v.strip())
        except ValueError:
            return None
        return int(f) if math.isfinite(f) and f.is_integer() else None
    return None


def _bool(v: Any) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    i = _int(v)
    if i is not None:
        return i != 0
    if isinstance(v, str) and v.strip().lower() in ("true", "false"):
        return v.strip().lower() == "true"
    return None


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)) and math.isfinite(v):
        return float(v)
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def active_numbers(defs: Iterable[AlarmDef], value: Any) -> Optional[set[str]]:
    """Alarm numbers active for this value of one tag, or None when the value cannot be read."""
    out: set[str] = set()
    readable = False
    for a in defs:
        if a.trigger == "bit":
            if a.bit is None:
                b = _bool(value)
                if b is None:
                    continue
                readable = True
                if b:
                    out.add(a.number)
            else:
                i = _int(value)
                if i is None:
                    continue
                readable = True
                if (i >> a.bit) & 1:
                    out.add(a.number)
        elif a.trigger == "value":
            n, want = _num(value), _num(a.trigger_value)
            if n is None or want is None:
                continue
            readable = True
            if n == want:
                out.add(a.number)
        elif a.trigger == "digital":
            b = _bool(value)
            if b is None:
                continue
            readable = True
            if b == ((a.trigger_value or "InputTrue").strip().lower() != "inputfalse"):
                out.add(a.number)
    return out if readable else None


class AlarmWordDecoder:
    def __init__(self, alarms: Iterable[AlarmDef]) -> None:
        self._by_tag: dict[str, list[AlarmDef]] = defaultdict(list)
        self._by_number: dict[tuple[str, str], AlarmDef] = {}
        for a in alarms:
            if a.tag and a.trigger in ("bit", "value", "digital"):
                self._by_tag[a.tag].append(a)
                self._by_number[(a.tag, a.number)] = a
        self._active: dict[str, set[str]] = {}

    @property
    def tags(self) -> set[str]:
        return set(self._by_tag)

    def update(self, tag: str, value: Any) -> tuple[list[AlarmDef], list[AlarmDef]]:
        """(raised, cleared) for a new value of `tag`, in alarm-map order."""
        defs = self._by_tag.get(tag)
        if not defs:
            return [], []
        now = active_numbers(defs, value)
        if now is None:
            return [], []
        before = self._active.get(tag, set())
        self._active[tag] = now
        raised = [a for a in defs if a.number in now and a.number not in before]
        cleared = [a for a in defs if a.number in before and a.number not in now]
        return raised, cleared

    def active(self) -> set[str]:
        return set().union(*self._active.values()) if self._active else set()

    def reset(self) -> None:
        """Forget what was active (after a reconnect the first reading raises active alarms again)."""
        self._active.clear()


__all__ = ["AlarmWordDecoder", "active_numbers"]
