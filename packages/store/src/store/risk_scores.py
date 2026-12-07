"""Saved risk scores per machine (table ``risk_score``, db/migrations/0001; RLS per tenant).

One row per refresh: ``score`` is the machine roll-up (worst device score) and ``components`` holds
every device score with its factors, the weights version and the inputs used (as JSON). The store
never computes a score: ``rules`` does, in the API. Reads return the newest row for a machine.

Also two reads the refresh needs: the storerooms of a machine's plant, and the catalog part each
device maps to (so ``store.catalog.latest_lifecycle`` can find its confirmed lifecycle record).
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from parser import normalize_catalog_number

from ._sql import one_or_none, require_visible, rows
from .errors import StoreInvalidInput
from .session import TenantSession

MAX_STOREROOMS = 20          # storerooms considered for one machine's plant
MAX_COMPONENTS_BYTES = 8 * 1024 * 1024
MAX_SCORE = 100


@dataclass(frozen=True)
class SavedRisk:
    id: UUID
    machine_id: UUID
    score: int
    components: dict[str, Any]
    computed_at: datetime


def _map(r) -> SavedRisk:
    comp = r.components if isinstance(r.components, dict) else json.loads(r.components or "{}")
    return SavedRisk(id=r.id, machine_id=r.machine_id, score=int(round(r.score)), components=comp,
                     computed_at=r.computed_at)


_COLS = "id, machine_id, score, components, computed_at"


def save(s: TenantSession, machine_id: UUID, *, score: int, components: dict[str, Any]) -> SavedRisk:
    """Store one refresh for a machine of the caller's tenant (another tenant's machine: StoreNotFound)."""
    if not isinstance(score, int) or not 0 <= score <= MAX_SCORE:
        raise StoreInvalidInput("score must be an integer 0-100", details={"field": "score"})
    body = json.dumps(components, sort_keys=True, default=str)
    if len(body) > MAX_COMPONENTS_BYTES:
        raise StoreInvalidInput("risk components too large", details={"field": "components",
                                                                       "limit": MAX_COMPONENTS_BYTES})
    require_visible(s, "machine", machine_id)   # FK checks bypass RLS
    r = one_or_none(
        s, f"insert into risk_score (tenant_id, machine_id, score, components) "
           f"values (:t, :m, :sc, cast(:c as jsonb)) returning {_COLS}",
        t=s.tenant_id, m=machine_id, sc=score, c=body)
    return _map(r)


def latest(s: TenantSession, machine_id: UUID) -> SavedRisk | None:
    """Newest saved scores of a machine, or None when it was never refreshed."""
    require_visible(s, "machine", machine_id)
    r = one_or_none(s, f"select {_COLS} from risk_score where machine_id = :m "
                       "order by computed_at desc, id desc limit 1", m=machine_id)
    return _map(r) if r is not None else None


def plant_storeroom_ids(s: TenantSession, machine_id: UUID) -> list[UUID]:
    """Storerooms of the plant the machine belongs to, by id (bounded)."""
    require_visible(s, "machine", machine_id)
    got = rows(s, "select st.id from storeroom st join line l on l.plant_id = st.plant_id "
                  "join machine m on m.line_id = l.id where m.id = :m order by st.id limit :n",
               m=machine_id, n=MAX_STOREROOMS)
    return [r.id for r in got]


_PARTS_SQL = """
select p.id, p.catalog_number, p.series, mf.name as manufacturer
from catalog_part p join manufacturer mf on mf.id = p.manufacturer_id
where p.catalog_number = any(:bases)
order by p.id
"""


def resolve_parts(s: TenantSession, devices: Sequence[Any]) -> dict[UUID, UUID]:
    """device id -> catalog part id, for ``StoredDevice``-like rows.

    The device's own ``catalog_part_id`` first, then a part of the same manufacturer, base catalog
    number and series, then the same manufacturer and base number with no series. No fuzzy match:
    a device with no such part has no entry (its lifecycle reads unknown).
    """
    out: dict[UUID, UUID] = {}
    rest = []
    for d in devices:
        if getattr(d, "catalog_part_id", None):
            out[d.id] = d.catalog_part_id
        else:
            rest.append(d)
    bases = sorted({d.device.catalog_number for d in rest if d.device.catalog_number})
    if not bases:
        return out
    by_key: dict[tuple[str, str, str | None], UUID] = {}
    for r in rows(s, _PARTS_SQL, bases=bases):
        base, _ = normalize_catalog_number(r.catalog_number)
        by_key.setdefault(((r.manufacturer or "").casefold(), base, r.series), r.id)
    for d in rest:
        vendor = (d.device.vendor or "").casefold()
        hit = by_key.get((vendor, d.device.catalog_number, d.device.series)) or \
            by_key.get((vendor, d.device.catalog_number, None))
        if hit is not None:
            out[d.id] = hit
    return out


__all__ = ["MAX_STOREROOMS", "SavedRisk", "latest", "plant_storeroom_ids", "resolve_parts", "save"]
