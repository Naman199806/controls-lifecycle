"""What the break-in tests found and is still open (brief 370). One entry per finding: what and where, never how.

A route listed here does not fail the walk; its own test is marked as expected to fail, and starts failing the day the
hole is closed so the entry is removed.
"""
from __future__ import annotations

from dataclasses import dataclass

CATEGORIES = {
    "stranger": "a caller with no sign-in was not refused",
    "revoked": "a revoked key got an answer",
    "expired": "an expired sign-in got an answer",
    "leak": "an answer showed the other company's data",
    "existence": "the answer for another company's id differs from the answer for an id nobody has",
    "timing": "another company's id takes visibly longer to answer than an id nobody has",
    "changed": "a table of the other company changed",
    "stored": "a row was stored that points at the other company",
    "crash": "a request made the server fail",
    "operator": "an operator was not refused on a setup route",
    "collector": "a collector key got past sign-in on a route a collector does not use",
}


@dataclass(frozen=True)
class Open:
    category: str
    where: str          # "METHOD /path", or a table
    severity: str       # high | medium | low
    what: str


#: Findings the walk reports by route or table. None is open (brief 371 closed the last six).
OPEN_ROUTES: tuple[Open, ...] = ()


def known(category: str) -> set[str]:
    return {e.where for e in OPEN_ROUTES if e.category == category}
