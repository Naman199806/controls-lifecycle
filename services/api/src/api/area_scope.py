"""The area filter for API routes (brief 346): rows from store, the split and the choice from rules.line_areas."""
from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

from rules import line_areas as la
from store import line_areas as repo

#: the `area` query parameter every filtered read takes
AREA_DESCRIPTION = ("One approved area of the line, or 'none' for the machines in no area. Left out, unknown, or a line "
                    "of 12 machines or fewer: the whole line.")


def split_of(s: Any, line_id: UUID) -> tuple[Optional[la.LineSplit], Any]:
    """(the split, or None when areas are not offered; the approval row, for "since when")."""
    saved = repo.approved_areas(s, line_id)
    if not saved.areas:
        return None, saved
    return la.split_line(saved.areas, repo.machine_ids(s, line_id)), saved


def scope_of(s: Any, line_id: UUID, area: Optional[str]) -> Optional[la.AreaScope]:
    if not area:
        return None
    return la.area_scope(split_of(s, line_id)[0], area)
