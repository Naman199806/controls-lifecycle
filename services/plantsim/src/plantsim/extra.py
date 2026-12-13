"""Checks that belong to one kind of fault (alarms, bad values, duplicates ...), on top of the common ones."""
from __future__ import annotations

from plantsim.compare import Check


def extra_checks(sc, truth, ev) -> list[Check]:
    return []


__all__ = ["extra_checks"]
