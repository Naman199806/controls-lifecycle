"""In-memory stand-in for store.assets (brief 64) on the v3 FakeDB, plus a llm_call_log recorder.

The mapping is the real parser plan (parser.assets.plan_assets); this fake only keeps rows per tenant.
DB-backed behaviour (upserts, RLS, review-queue rows) is covered by packages/store/tests/test_assets_db.py
and test_assets_db.py here.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import store
from parser.assets import MACHINE_CATEGORIES, plan_assets
from store.assets import (
    AI_STATUSES, DEFAULT_PLANT, SOURCE_KIND, UNASSIGNED_LINE, AssetImport, AssetMachine, NeedsReview, ProposalIn,
    SavedAssets,
)
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.models import Evidence, Extraction


def _unresolved(m: dict) -> bool:
    return m["oem"] is None or m["model"] is None or m["category"] == "other"


@dataclass
class FakeAssets:
    db: Any
    ProposalIn = ProposalIn
    imports: dict = field(default_factory=dict)       # id -> (tenant, dict)
    proposals: dict = field(default_factory=dict)     # id -> (tenant, Extraction)

    # ---- helpers
    def _machines(self, s):
        return [r for r in self.db.visible(s, "machine") if r.data.get("external_id")]

    def _as_machine(self, s, r) -> AssetMachine:
        d = r.data
        line = next((ln for ln in self.db.visible(s, "line") if ln.id == d["line_id"]), None)
        return AssetMachine(id=r.id, name=d["name"], line_id=d["line_id"], line_name=line.name if line else None,
                            external_id=d.get("external_id"), source_format=d.get("source_format"),
                            source_row=d.get("source_row"), oem=d.get("oem"), model=d.get("model"),
                            serial_number=d.get("serial_number"), category=d.get("category", "other"),
                            criticality=d.get("criticality"), commissioned_year=d.get("commissioned_year"),
                            location=d.get("location"), parent_machine_id=d.get("parent_machine_id"),
                            import_id=d.get("asset_import_id"))

    # ---- import
    def save_import(self, s, filename, result, *, plant_id=None, document_id=None) -> SavedAssets:
        if plant_id is not None:
            self.db.get(s, "plant", plant_id)
            pid = plant_id
        else:
            found = [p for p in self.db.visible(s, "plant") if p.name == DEFAULT_PLANT]
            pid = found[0].id if found else self.db.insert(s, "plant", name=DEFAULT_PLANT).id
        imp_id = uuid4()
        plans = plan_assets(result.assets)
        lines = {ln.name: ln.id for ln in self.db.visible(s, "line", plant_id=pid)}
        lines_created = created = updated = 0
        ids = {}
        for p in plans:
            key = p.line_name or UNASSIGNED_LINE
            if key not in lines:
                lines[key] = self.db.insert(s, "line", plant_id=pid, name=key).id
                lines_created += 1
            hit = [m for m in self._machines(s) if m.data["external_id"] == p.row.external_id
                   and m.data["source_format"] == result.format]
            data = dict(name=p.name, line_id=lines[key], serial_number=p.row.serial, criticality=p.row.criticality,
                        commissioned_year=p.row.install_year, location=p.row.location,
                        external_id=p.row.external_id, source_format=result.format, source_row=p.row.source_row,
                        asset_import_id=imp_id, source_text=p.ai_text or None, downtime_cost_per_hour=None)
            if hit:
                m = hit[0]
                m.data.update(data)
                m.data["oem"] = p.manufacturer or m.data.get("oem")
                m.data["model"] = p.model or m.data.get("model")
                if p.category != "other":
                    m.data["category"] = p.category
                updated += 1
            else:
                m = self.db.insert(s, "machine", oem=p.manufacturer, model=p.model, category=p.category,
                                   parent_machine_id=None, **data)
                created += 1
            ids[p.row.external_id] = m
        for p in plans:
            ids[p.row.external_id].data["parent_machine_id"] = (ids[p.parent_external_id].id
                                                                if p.parent_external_id else None)
        rec = dict(id=imp_id, filename=filename, format=result.format, plant_id=pid, total_rows=result.total_rows,
                   imported_rows=len(result.assets), rejected_rows=len(result.rejected), machines_created=created,
                   machines_updated=updated, lines_created=lines_created, clean_rows=sum(p.clean for p in plans),
                   needs_review_rows=sum(_unresolved(m.data) for m in ids.values()), proposals=0,
                   ai_status="not_needed",
                   rejected=[{"row": r.row_number, "reason": r.reason} for r in result.rejected],
                   created_at=datetime.now(timezone.utc))
        self.imports[imp_id] = (s.tenant_id, rec)
        todo = self.needs_review(s, imp_id)
        rec["ai_status"] = "skipped" if todo else "not_needed"
        return SavedAssets(import_=self.get_import(s, imp_id), needs_ai=todo)

    def needs_review(self, s, import_id, limit=50_000):
        self.get_import(s, import_id)
        blocked = {x.payload["machine_id"] for t, x in self.proposals.values()
                   if t == s.tenant_id and x.status in ("proposed", "rejected")}
        ms = [m for m in self._machines(s) if m.data["asset_import_id"] == import_id and _unresolved(m.data)
              and m.data.get("source_text") and str(m.id) not in blocked]
        ms.sort(key=lambda m: m.data["source_row"])
        return [NeedsReview(machine_id=m.id, external_id=m.data["external_id"], source_row=m.data["source_row"],
                            text=m.data["source_text"], reasons=()) for m in ms[:limit]]

    def record_proposals(self, s, import_id, proposals, *, model, ai_status):
        if ai_status not in AI_STATUSES:
            raise StoreInvalidInput(f"unknown ai_status {ai_status!r}")
        rec = self._rec(s, import_id)
        n = 0
        for p in proposals:
            xid = uuid4()
            payload = dict(p.payload, kind="asset_normalize", machine_id=str(p.machine_id),
                           import_id=str(import_id), external_id=p.external_id, status="proposed")
            ev = Evidence(id=uuid4(), kind="text_span", excerpt=p.evidence,
                          locator={"file": rec["filename"], "row": p.source_row, "external_id": p.external_id})
            self.proposals[xid] = (s.tenant_id, Extraction(
                id=xid, source_kind=SOURCE_KIND, source_document_id=None, target_table="machine", target_id=None,
                payload=payload, confidence=Decimal(str(p.confidence)), model=model, status="proposed",
                reviewed_by=None, reviewed_at=None, created_at=datetime.now(timezone.utc), evidence=[ev]))
            n += 1
        rec["proposals"] += n
        rec["ai_status"] = ai_status
        return n

    def set_ai_status(self, s, import_id, ai_status):
        self._rec(s, import_id)["ai_status"] = ai_status

    def _rec(self, s, import_id) -> dict:
        got = self.imports.get(UUID(str(import_id)))
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound(f"asset import {import_id} not found")
        return got[1]

    def get_import(self, s, import_id) -> AssetImport:
        return AssetImport(**self._rec(s, import_id))

    # ---- read
    def list_machines(self, s, import_id, cursor=None, limit=None):
        self.get_import(s, import_id)
        ms = [self._as_machine(s, m) for m in self._machines(s) if m.data["asset_import_id"] == import_id]
        return self.db.page(ms, cursor, limit)

    def get_machine(self, s, machine_id):
        return self._as_machine(s, self.db.get(s, "machine", machine_id))

    def list_unmatched(self, s, import_id=None, cursor=None, limit=None):
        ms = [self._as_machine(s, m) for m in self._machines(s)
              if _unresolved(m.data) and (import_id is None or m.data["asset_import_id"] == import_id)]
        return self.db.page(ms, cursor, limit)

    def list_proposals(self, s, import_id=None, *, max_confidence=None, cursor=None, limit=None):
        xs = [x for t, x in self.proposals.values() if t == s.tenant_id and x.status == "proposed"
              and (import_id is None or x.payload["import_id"] == str(import_id))
              and (max_confidence is None or float(x.confidence) <= max_confidence)]
        return self.db.page(xs, cursor, limit)

    def accept_proposal(self, s, extraction_id, reviewer, *, manufacturer=None, model=None, category=None):
        got = self.proposals.get(UUID(str(extraction_id)))
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound(f"extraction {extraction_id} not found")
        x = got[1]
        if x.status != "proposed":
            raise StoreInvalidTransition(f"extraction {extraction_id} is {x.status}, not proposed")
        p = x.payload
        cat = category if category is not None else p.get("category") or "other"
        if cat not in MACHINE_CATEGORIES:
            raise StoreInvalidInput(f"unknown category {cat!r}")
        m = self.db.get(s, "machine", p["machine_id"])
        m.data["oem"] = (manufacturer if manufacturer is not None else p.get("manufacturer")) or m.data.get("oem")
        m.data["model"] = (model if model is not None else p.get("model")) or m.data.get("model")
        if cat != "other":
            m.data["category"] = cat
        done = replace(x, status="confirmed", target_id=m.id, reviewed_by=reviewer,
                       reviewed_at=datetime.now(timezone.utc))
        self.proposals[x.id] = (s.tenant_id, done)
        return self._as_machine(s, m), done


class CallLog:
    """Stand-in for store.llm_call_log + service_session: records rows in memory."""

    def __init__(self):
        self.rows: list[dict] = []

    def record(self, svc, **row):
        self.rows.append(row)
        return uuid4()


def install_fake_assets(monkeypatch, db) -> tuple[FakeAssets, CallLog]:
    repo, calls = FakeAssets(db), CallLog()
    monkeypatch.setattr(store, "assets", repo, raising=False)
    monkeypatch.setattr(store, "llm_call_log", calls)

    @contextmanager
    def fake_service_session(engine):
        yield SimpleNamespace()

    monkeypatch.setattr(store, "service_session", fake_service_session)
    return repo, calls
