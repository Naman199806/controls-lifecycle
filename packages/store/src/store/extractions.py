"""Extraction repository: proposals awaiting human review, with their evidence.

A proposal is never applied by this module. ``confirm`` records the reviewer's
decision and the row it was applied to; the caller writes the target row.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID

from ._sql import one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .models import Evidence, EvidenceIn, Extraction
from .pagination import Page
from .session import TenantSession

# Must match the latest CHECK constraint on extraction.source_kind (db/migrations/0005).
SOURCE_KINDS = frozenset({"l5x", "aml", "gxworks_csv", "nameplate_photo", "manual_pdf",
                          "storeroom_csv", "chat", "web_page", "asset_register"})
MAX_REASON_CHARS = 1000
# Must match the CHECK constraint on evidence.kind (db/migrations/0002).
EVIDENCE_KINDS = frozenset({"image_region", "file_line", "url", "text_span"})

_COLS = ("id, source_kind, source_document_id, target_table, target_id, payload, confidence, "
         "model, status, reviewed_by, reviewed_at, created_at, review_reason")
_SELECT = f"select {_COLS} from extraction"


def _map(r, evidence: list[Evidence] | None = None) -> Extraction:
    return Extraction(
        id=r.id, source_kind=r.source_kind, source_document_id=r.source_document_id,
        target_table=r.target_table, target_id=r.target_id, payload=r.payload,
        confidence=Decimal(r.confidence), model=r.model, status=r.status,
        reviewed_by=r.reviewed_by, reviewed_at=r.reviewed_at, created_at=r.created_at,
        evidence=list(evidence or []), review_reason=r.review_reason,
    )


def _evidence_for(s: TenantSession, ids: list[UUID]) -> dict[UUID, list[Evidence]]:
    out: dict[UUID, list[Evidence]] = {i: [] for i in ids}
    if not ids:
        return out
    for r in rows(s, "select id, extraction_id, kind, locator, excerpt from evidence "
                     "where extraction_id = any(:ids) order by id", ids=ids):
        out[r.extraction_id].append(Evidence(id=r.id, kind=r.kind, locator=r.locator, excerpt=r.excerpt))
    return out


def _not_found(extraction_id: UUID) -> StoreNotFound:
    return StoreNotFound(f"extraction {extraction_id} not found",
                         details={"table": "extraction", "id": str(extraction_id)})


def propose(
    s: TenantSession, *, source_kind: str, target_table: str, payload: dict[str, Any],
    confidence: Decimal | float, model: str | None = None,
    source_document_id: UUID | None = None, evidence: Iterable[EvidenceIn] = (),
) -> Extraction:
    if source_kind not in SOURCE_KINDS:
        raise StoreInvalidInput(
            f"unknown source_kind {source_kind!r}",
            details={"source_kind": source_kind, "allowed": sorted(SOURCE_KINDS)},
        )
    evidence = list(evidence)
    bad = sorted({e.kind for e in evidence} - EVIDENCE_KINDS)
    if bad:
        raise StoreInvalidInput(
            f"unknown evidence kind {bad[0]!r}",
            details={"evidence_kind": bad[0], "allowed": sorted(EVIDENCE_KINDS)},
        )
    if source_document_id is not None:
        require_visible(s, "document", source_document_id)
    r = one_or_none(
        s,
        "insert into extraction (tenant_id, source_kind, source_document_id, target_table, payload, "
        "confidence, model) values (:t, :sk, :doc, :tt, cast(:p as jsonb), :c, :m) "
        f"returning {_COLS}",
        t=s.tenant_id, sk=source_kind, doc=source_document_id, tt=target_table,
        p=json.dumps(payload), c=Decimal(str(confidence)), m=model,
    )
    ev: list[Evidence] = []
    for e in evidence:
        er = one_or_none(
            s,
            "insert into evidence (tenant_id, extraction_id, kind, locator, excerpt) "
            "values (:t, :x, :k, cast(:l as jsonb), :e) returning id, kind, locator, excerpt",
            t=s.tenant_id, x=r.id, k=e.kind, l=json.dumps(e.locator), e=e.excerpt,
        )
        ev.append(Evidence(id=er.id, kind=er.kind, locator=er.locator, excerpt=er.excerpt))
    return _map(r, ev)


def get(s: TenantSession, extraction_id: UUID) -> Extraction:
    r = one_or_none(s, _SELECT + " where id = :id", id=extraction_id)
    if r is None:
        raise _not_found(extraction_id)
    return _map(r, _evidence_for(s, [r.id])[r.id])


def _review(s: TenantSession, extraction_id: UUID, reviewer: UUID, status: str,
            target_id: UUID | None, reason: str | None = None) -> Extraction:
    cur = one_or_none(s, "select status from extraction where id = :id for update", id=extraction_id)
    if cur is None:
        raise _not_found(extraction_id)
    if cur.status != "proposed":
        raise StoreInvalidTransition(
            f"extraction {extraction_id} is {cur.status}, not proposed",
            details={"id": str(extraction_id), "from": cur.status, "to": status},
        )
    r = one_or_none(
        s,
        "update extraction set status = :st, reviewed_by = :rv, reviewed_at = now(), "
        "target_id = coalesce(cast(:tg as uuid), target_id), review_reason = :rs "
        f"where id = :id returning {_COLS}",
        st=status, rv=reviewer, tg=target_id, rs=reason, id=extraction_id,
    )
    return _map(r, _evidence_for(s, [r.id])[r.id])


def confirm(s: TenantSession, extraction_id: UUID, reviewer: UUID,
            target_id: UUID | None = None) -> Extraction:
    """Mark a proposal confirmed. ``target_id`` is the row the reviewer applied it to."""
    if target_id is None:
        cur = one_or_none(s, "select target_id from extraction where id = :id", id=extraction_id)
        if cur is None:
            raise _not_found(extraction_id)
        if cur.target_id is None:
            raise StoreInvalidTransition(
                f"extraction {extraction_id} needs a target_id to be confirmed",
                details={"id": str(extraction_id), "to": "confirmed"},
            )
    return _review(s, extraction_id, reviewer, "confirmed", target_id)


def reject(s: TenantSession, extraction_id: UUID, reviewer: UUID,
           reason: str | None = None) -> Extraction:
    """Mark a proposal rejected, keeping the reviewer's reason (at most 1000 chars)."""
    if reason is not None and len(reason) > MAX_REASON_CHARS:
        raise StoreInvalidInput(f"reason longer than {MAX_REASON_CHARS} characters",
                                details={"max": MAX_REASON_CHARS})
    return _review(s, extraction_id, reviewer, "rejected", None, reason)


Kind = tuple[str, str]   # (source_kind, target_table)


def _check_kinds(kinds: Iterable[Kind]) -> list[Kind]:
    out = []
    for k in kinds:
        if not (isinstance(k, tuple) and len(k) == 2 and all(isinstance(v, str) and v for v in k)):
            raise StoreInvalidInput("each kind is a (source_kind, target_table) pair", details={"kind": str(k)})
        out.append(k)
    return sorted(set(out))


def _pending_list_name(kinds: list[Kind] | None) -> str:
    """Cursor name: a cursor is valid only for the same set of kinds it was issued for."""
    if kinds is None:
        return "extraction_pending"
    return "extraction_pending:" + ",".join(f"{sk}/{tt}" for sk, tt in sorted(set(kinds)))


def _kinds_where(kinds: list[Kind]) -> tuple[str, dict[str, str]]:
    params: dict[str, str] = {}
    parts = []
    for i, (sk, tt) in enumerate(kinds):
        params[f"k_sk{i}"], params[f"k_tt{i}"] = sk, tt
        parts.append(f"(source_kind = :k_sk{i} and target_table = :k_tt{i})")
    return "(" + " or ".join(parts) + ")", params


def list_pending(s: TenantSession, cursor: str | None = None, limit: int | None = None,
                 only: Kind | None = None, kinds: Iterable[Kind] | None = None) -> Page[Extraction]:
    """Pending proposals, oldest first (keyset on id), with their evidence.

    ``kinds`` narrows to some (source_kind, target_table) pairs; ``only`` is the one-pair form. A cursor
    only continues the list it came from: one issued for other kinds is refused (StoreInvalidCursor).
    """
    if only is not None and kinds is not None:
        raise StoreInvalidInput("give only or kinds, not both")
    picked = _check_kinds([only] if only is not None else kinds) if (only or kinds is not None) else None
    if picked is not None and not picked:
        raise StoreInvalidInput("kinds must name at least one (source_kind, target_table) pair")
    where, params = ["status = 'proposed'"], {}
    if picked:
        clause, params = _kinds_where(picked)
        where.append(clause)
    page = paged_by_id(s, _pending_list_name(picked), _SELECT, where, params, cursor, limit, _map)
    ev = _evidence_for(s, [x.id for x in page.items])
    return Page(items=[replace(x, evidence=ev[x.id]) for x in page.items], next_cursor=page.next_cursor)


def count_pending(s: TenantSession, kinds: Iterable[Kind]) -> dict[Kind, int]:
    """Pending proposals per (source_kind, target_table) among ``kinds``; kinds with none are left out."""
    picked = _check_kinds(kinds)
    if not picked:
        return {}
    clause, params = _kinds_where(picked)
    got = rows(s, "select source_kind, target_table, count(*) as n from extraction "
                  f"where status = 'proposed' and {clause} group by source_kind, target_table", **params)
    return {(r.source_kind, r.target_table): int(r.n) for r in got}
