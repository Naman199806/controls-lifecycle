"""Manual passages and their embeddings (brief 355, db/migrations/0355). Always under the company's RLS."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence
from uuid import UUID

from sqlalchemy import text

from ._sql import execute, require_visible, rows
from .errors import StoreInvalidInput
from .session import TenantSession

MAX_ROWS = 5000            # per document
MAX_TEXT = 2000
MAX_NEAR = 50


@dataclass(frozen=True)
class PassageRow:
    page: int
    line: int
    text: str
    vector: Sequence[float]


@dataclass(frozen=True)
class NearPassage:
    document_id: UUID
    page: int
    line: int
    similarity: float


def _literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def replace(s: TenantSession, document_id: UUID, model: str, passages: Sequence[PassageRow]) -> int:
    """One document's passages, replacing what was there. A vector of zeros has no direction and is left out."""
    if len(passages) > MAX_ROWS:
        raise StoreInvalidInput(f"at most {MAX_ROWS} passages per document", details={"got": len(passages)})
    require_visible(s, "document", document_id)
    execute(s, "delete from manual_passage where document_id = :d", d=document_id)
    values = [{"t": s.tenant_id, "d": document_id, "m": model, "p": p.page, "l": p.line, "x": p.text[:MAX_TEXT],
               "v": _literal(p.vector)} for p in passages if p.text and any(p.vector)]
    if values:
        s.conn.execute(text("insert into manual_passage (tenant_id, document_id, model, page, line, text, embedding) "
                            "values (:t, :d, :m, :p, :l, :x, cast(:v as vector)) on conflict do nothing"), values)
    return len(values)


def near(s: TenantSession, document_ids: Sequence[UUID], model: str, vector: Sequence[float], *,
         min_similarity: float, limit: int = MAX_NEAR) -> list[NearPassage]:
    """The passages of these documents closest to ``vector`` (cosine), only those at or above ``min_similarity``."""
    if not document_ids or not any(vector):
        return []
    got = rows(s, "select document_id, page, line, similarity from ("
                  "select document_id, page, line, "
                  "case when vector_dims(embedding) = :n then 1 - (embedding <=> cast(:v as vector)) end as similarity "
                  "from manual_passage where document_id = any(:d) and model = :m) q "
                  "where similarity >= :floor order by similarity desc, document_id, page, line limit :lim",
               d=list(document_ids), m=model, v=_literal(vector), n=len(vector), floor=min_similarity,
               lim=max(1, min(limit, MAX_NEAR)))
    return [NearPassage(r.document_id, r.page, r.line, float(r.similarity)) for r in got]


__all__ = ["MAX_NEAR", "MAX_ROWS", "NearPassage", "PassageRow", "near", "replace"]
