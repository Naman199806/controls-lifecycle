"""In-memory stand-ins for the store pieces the troubleshooting flow uses (brief 73), on top of the
manuals fake: fault-code proposals and library, machine manuals, key parts, work orders. Per-tenant
rows and the real store errors. The real store.fault_codes is covered by
packages/store/tests/test_fault_codes_db.py."""
from __future__ import annotations

import sys
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import store
import store.fault_codes as real_fault_codes

from manuals_fake import FakeManualStore, install_fake_manuals


def _now():
    return datetime.now(timezone.utc)


class FakeTroubleshootStore:
    def __init__(self, base: FakeManualStore, machine_get):
        self.base = base
        self.machine_get = machine_get                       # (s, machine_id) -> machine (raises StoreNotFound)
        self.library: list[tuple[str, real_fault_codes.FaultCode]] = []
        self.key_parts: dict[str, list] = {}                 # machine_id -> KeyPartRow-like
        self.orders: dict[str, list] = {}                    # machine_id -> StoredWorkOrder-like

    def _mine(self, s, machine_id):
        self.machine_get(s, machine_id)
        return [x for t, x in self.base.extractions.values()
                if t == str(s.tenant_id) and (x.source_kind, x.target_table) == ("manual_pdf", "fault_code")
                and x.payload.get("machine_id") == str(machine_id)]

    def list_proposals(self, s, machine_id, *, status=None, document_id=None, cursor=None, limit=None):
        out = [x for x in self._mine(s, machine_id) if (not status or x.status == status)
               and (not document_id or x.source_document_id == document_id)]
        return store.Page(items=out[: limit or 100], next_cursor=None)

    def existing_keys(self, s, machine_id, document_id):
        return {(x.payload["code_key"], x.payload["page"]) for x in self._mine(s, machine_id)
                if x.source_document_id == document_id}

    def confirm(self, s, extraction_id, reviewer):
        x = self.base.get(s, extraction_id)
        if x.status != "proposed":
            raise store.StoreInvalidTransition(f"proposal is {x.status}, not proposed")
        pl = x.payload
        m = self.machine_get(s, UUID(pl["machine_id"]))
        ev = next(e for e in x.evidence if e.kind == "text_span")
        docs = {d.id: d for d in self.base.documents.values()}
        row = real_fault_codes.FaultCode(
            id=uuid4(), machine_id=UUID(pl["machine_id"]), oem=getattr(m, "oem", None),
            model=getattr(m, "model", None), code=pl["code"], code_key=pl["code_key"], meaning=pl.get("meaning"),
            causes=tuple(pl.get("causes") or ()), remedy=pl.get("remedy"), source_document_id=x.source_document_id,
            page=pl["page"], line=ev.locator.get("line"), quote=ev.excerpt, origin=pl.get("origin", "rule"),
            extraction_id=x.id, confirmed_by=reviewer, created_at=_now(),
            document_filename=getattr(docs.get(x.source_document_id), "filename", None))
        self.base.confirm(s, extraction_id, reviewer, target_id=row.id)
        self.library.append((str(s.tenant_id), row))
        return row

    def list_for_machine(self, s, machine_id, limit=2000):
        self.machine_get(s, machine_id)
        return [f for t, f in self.library if t == str(s.tenant_id) and f.machine_id == machine_id]

    def lookup(self, s, machine_id, code):
        from parser.documents.fault_codes import normalize_fault_code

        key = normalize_fault_code(code)
        return [f for f in self.list_for_machine(s, machine_id) if f.code_key == key]

    def machine_manuals(self, s, machine_id, limit=5):
        self.machine_get(s, machine_id)
        doc_ids = {x.source_document_id for t, x in self.base.extractions.values()
                   if t == str(s.tenant_id) and x.payload.get("machine_id") == str(machine_id)}
        docs = [d for d in self.base.documents.values() if d.id in doc_ids]
        return [real_fault_codes.MachineManual(d.id, d.filename, d.storage_ref, d.created_at) for d in docs][:limit]


def install_fake_troubleshoot(monkeypatch, machine_get) -> FakeTroubleshootStore:
    base = install_fake_manuals(monkeypatch, machine_ok=machine_get)
    f = FakeTroubleshootStore(base, machine_get)
    mod = SimpleNamespace(FaultCode=real_fault_codes.FaultCode, MachineManual=real_fault_codes.MachineManual,
                          list_proposals=f.list_proposals, existing_keys=f.existing_keys, confirm=f.confirm,
                          list_for_machine=f.list_for_machine, lookup=f.lookup, machine_manuals=f.machine_manuals)
    monkeypatch.setattr(store, "fault_codes", mod, raising=False)
    monkeypatch.setitem(sys.modules, "store.fault_codes", mod)
    monkeypatch.setattr(store, "risk_scores", SimpleNamespace(
        key_parts=lambda s, mid: f.key_parts.get(str(mid), []),
        machine_history=lambda s, mid: f.orders.get(str(mid), []),
        plant_storeroom_ids=lambda s, mid: []))
    store.catalog.latest_lifecycle = lambda s, ids: {}
    return f


def key_part(catalog_number, description, manufacturer=None):
    return SimpleNamespace(catalog_part_id=uuid4(), manufacturer=manufacturer, catalog_number=catalog_number,
                           series=None, description=description)


def work_order(external_id, opened, description, failure_code=None, part_ref=None):
    return SimpleNamespace(external_id=external_id, opened_at=opened, closed_at=opened, description=description,
                           failure_code=failure_code, downtime_minutes=60, type="corrective", part_ref=part_ref)


__all__ = ["FakeTroubleshootStore", "install_fake_troubleshoot", "key_part", "replace", "work_order"]
