"""A person named on a ticket, a team or an incident action belongs to the company (brief 371).

One answer for a person of another company and for an id nobody has: "not found". Someone already named on the
record may stay, so a person who left does not block an edit of it.
"""
from __future__ import annotations

from typing import Any, Iterable


def members_among(s: Any, ids: set[str]) -> set[str]:
    from store import tenants

    return tenants.members_among(s, ids)


def require_members(s: Any, ids: Iterable[Any], *, keep: Iterable[Any] = ()) -> None:
    wanted = {str(i) for i in ids if i is not None} - {str(k) for k in keep if k is not None}
    if wanted and wanted - members_among(s, wanted):
        from store.errors import StoreNotFound

        raise StoreNotFound("Person not found", details={"table": "person"})


__all__ = ["members_among", "require_members"]
