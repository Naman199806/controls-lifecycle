"""In-memory stand-ins for the store pieces the manuals flow uses (documents, extractions, catalog,
manual_parts, sessions, llm_call_log). Per-tenant rows and the real store errors, so isolation and
review transitions are observable. Shared by route and e2e tests; the real store.manual_parts is
covered by packages/store/tests/test_manual_parts_db.py."""
from __future__ import annotations

import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import store
import store.manual_parts as real_manual_parts
from parser import normalize_catalog_number
from store.manual_scans import MachineManualScan
from store.models import Evidence, Extraction


def _now():
    return datetime.now(timezone.utc)


class FakeManualStore:
    def __init__(self, machine_ok=None):
        self.extractions: dict[UUID, tuple[str, Extraction]] = {}   # id -> (tenant, row)
        self.documents: dict[tuple[str, str], SimpleNamespace] = {}
        self.parts: dict[tuple[str, str, str | None], UUID] = {}     # shared catalog
        self.usage: list[dict] = []
        self.scans: dict[tuple[str, str, str], object] = {}
        self.machine_ok = machine_ok

    # -- documents --
    def doc_create(self, s, kind, filename, sha256, size_bytes, storage_ref, uploaded_by=None):
        key = (str(s.tenant_id), sha256)
        if key not in self.documents:
            self.documents[key] = SimpleNamespace(id=uuid4(), kind=kind, filename=filename, sha256=sha256,
                                                  size_bytes=size_bytes, storage_ref=storage_ref,
                                                  created_at=_now(), status="uploaded")
        return self.documents[key]

    def doc_get(self, s, document_id):
        for (tenant, _), d in self.documents.items():
            if tenant == str(s.tenant_id) and d.id == document_id:
                return d
        raise store.StoreNotFound(f"document {document_id} not found")

    # -- manual_scans (the real one is covered by packages/store/tests/test_manual_scans_db.py) --
    def scan_register(self, s, machine_id, document_id, *, page_count, pages_read, text_pages, scan_pages):
        key = (str(s.tenant_id), str(machine_id), str(document_id))
        if key in self.scans and self.scans[key].scan_state != "unavailable":
            return self.scans[key], False
        self.scans[key] = MachineManualScan(
            id=uuid4(), machine_id=machine_id, document_id=document_id, page_count=page_count, pages_read=pages_read,
            text_pages=text_pages, scan_pages=tuple(scan_pages), scan_done=0, scan_failed=0,
            scan_state="reading" if scan_pages else "none", parts_found=0, codes_found=0, carry_parts=None,
            carry_faults=None, updated_at=_now())
        return self.scans[key], bool(scan_pages)

    def scan_get(self, s, machine_id, document_id):
        return self.scans.get((str(s.tenant_id), str(machine_id), str(document_id)))

    def scan_list(self, s, machine_id, limit=500):
        return [r for (t, m, _), r in self.scans.items() if t == str(s.tenant_id) and m == str(machine_id)]

    def _scan(self, id_):
        return next((k, r) for k, r in self.scans.items() if r.id == id_)

    def scan_advance(self, s, id_, *, expected_done, failed=False, parts=0, codes=0, carry_parts=None,
                     carry_faults=None, unread=None):
        key, r = self._scan(id_)
        if r.scan_done != expected_done or r.scan_state != "reading":
            return False
        found = ({"page": r.scan_pages[r.scan_done], "reason": unread},) if unread else ()
        self.scans[key] = replace(
            r, unread_tables=r.unread_tables + found, scan_done=r.scan_done + 1, scan_failed=r.scan_failed + int(failed), parts_found=r.parts_found + parts,
            codes_found=r.codes_found + codes, carry_parts=carry_parts, carry_faults=carry_faults,
            scan_state="done" if r.scan_done + 1 >= len(r.scan_pages) else "reading", updated_at=_now())
        return True

    def scan_set_state(self, s, id_, state):
        key, r = self._scan(id_)
        self.scans[key] = replace(r, scan_state=state, updated_at=_now())

    def scans_module(self):
        return SimpleNamespace(register=self.scan_register, get=self.scan_get, list_for_machine=self.scan_list,
                               advance=self.scan_advance, set_state=self.scan_set_state,
                               MachineManualScan=MachineManualScan)

    # -- extractions --
    def propose(self, s, *, source_kind, target_table, payload, confidence, model=None,
                source_document_id=None, evidence=()):
        x = Extraction(id=uuid4(), source_kind=source_kind, source_document_id=source_document_id,
                       target_table=target_table, target_id=None, payload=dict(payload),
                       confidence=Decimal(str(confidence)), model=model, status="proposed", reviewed_by=None,
                       reviewed_at=None, created_at=_now(),
                       evidence=[Evidence(uuid4(), e.kind, dict(e.locator), e.excerpt) for e in evidence])
        self.extractions[x.id] = (str(s.tenant_id), x)
        return x

    def get(self, s, extraction_id):
        tenant, x = self.extractions.get(extraction_id, (None, None))
        if x is None or tenant != str(s.tenant_id):
            raise store.StoreNotFound(f"extraction {extraction_id} not found")
        return x

    def _review(self, s, extraction_id, reviewer, status, target_id=None, reason=None):
        x = self.get(s, extraction_id)
        if x.status != "proposed":
            raise store.StoreInvalidTransition(f"extraction {extraction_id} is {x.status}, not proposed")
        x = replace(x, status=status, reviewed_by=reviewer, reviewed_at=_now(),
                    target_id=target_id or x.target_id, review_reason=reason)
        self.extractions[x.id] = (str(s.tenant_id), x)
        return x

    def confirm(self, s, extraction_id, reviewer, target_id=None):
        return self._review(s, extraction_id, reviewer, "confirmed", target_id)

    def reject(self, s, extraction_id, reviewer, reason=None):
        return self._review(s, extraction_id, reviewer, "rejected", None, reason)

    def list_pending(self, s, cursor=None, limit=None, only=None):
        items = [x for t, x in self.extractions.values() if t == str(s.tenant_id) and x.status == "proposed"
                 and (only is None or (x.source_kind, x.target_table) == only)]
        return store.Page(items=items, next_cursor=None)

    # -- catalog (service role) --
    def ensure_part(self, svc, manufacturer, catalog_number):
        base, series = normalize_catalog_number(catalog_number)
        return self.parts.setdefault((manufacturer, base, series), uuid4())

    def _catalog(self, part_id):
        for (m, base, series), pid in self.parts.items():
            if pid == part_id:
                return m, base, series
        return None, None, None

    # -- manual_parts --
    def _mine(self, s, machine_id):
        if self.machine_ok is not None:
            self.machine_ok(s, machine_id)
        return [x for t, x in self.extractions.values()
                if t == str(s.tenant_id) and x.source_kind == "manual_pdf"
                and x.target_table == "machine_spare_part" and x.payload.get("machine_id") == str(machine_id)]

    def list_for_machine(self, s, machine_id, *, status=None, document_id=None, cursor=None, limit=None):
        out = []
        for x in self._mine(s, machine_id):
            if (status and x.status != status) or (document_id and x.source_document_id != document_id):
                continue
            m, base, series = self._catalog(x.target_id) if x.status == "confirmed" else (None, None, None)
            out.append(real_manual_parts.ManualPart(extraction=x, catalog_manufacturer=m, catalog_number=base,
                                                    catalog_series=series))
        return store.Page(items=out[: limit or 100], next_cursor=None)

    def list_manuals(self, s, machine_id, limit=100):
        by_doc: dict[UUID, list[Extraction]] = {r.document_id: [] for r in self.scan_list(s, machine_id)}
        for x in self._mine(s, machine_id):
            by_doc.setdefault(x.source_document_id, []).append(x)
        docs = {d.id: d for d in self.documents.values()}
        return [real_manual_parts.ManualSummary(
            document_id=did, filename=docs[did].filename, size_bytes=docs[did].size_bytes,
            created_at=docs[did].created_at, proposed=sum(x.status == "proposed" for x in xs),
            confirmed=sum(x.status == "confirmed" for x in xs), rejected=sum(x.status == "rejected" for x in xs))
            for did, xs in by_doc.items()]

    def existing_keys(self, s, machine_id, document_id):
        return {(x.payload["catalog_number"], x.payload.get("series"), x.payload["page"])
                for x in self._mine(s, machine_id) if x.source_document_id == document_id}


def install_fake_manuals(monkeypatch, machine_ok=None) -> FakeManualStore:
    """Patch store.* with the fake. ``machine_ok(s, machine_id)`` may raise StoreNotFound (tenant check)."""
    f = FakeManualStore(machine_ok)
    monkeypatch.setattr(store, "manual_scans", f.scans_module(), raising=False)
    monkeypatch.setitem(sys.modules, "store.manual_scans", f.scans_module())
    mp_mod = SimpleNamespace(
        ManualPart=real_manual_parts.ManualPart, ManualSummary=real_manual_parts.ManualSummary,
        list_for_machine=f.list_for_machine, list_manuals=f.list_manuals, existing_keys=f.existing_keys)
    monkeypatch.setattr(store, "manual_parts", mp_mod, raising=False)
    monkeypatch.setitem(sys.modules, "store.manual_parts", mp_mod)
    monkeypatch.setattr(store, "documents", SimpleNamespace(create=f.doc_create, get=f.doc_get))
    monkeypatch.setattr(store, "extractions", SimpleNamespace(
        propose=f.propose, get=f.get, confirm=f.confirm, reject=f.reject, list_pending=f.list_pending))
    monkeypatch.setattr(store, "catalog", SimpleNamespace(ensure_part=f.ensure_part))

    @contextmanager
    def service_session(engine):
        yield SimpleNamespace(role="service")

    monkeypatch.setattr(store, "service_session", service_session)
    monkeypatch.setattr(store, "llm_call_log", SimpleNamespace(record=lambda s, **kw: f.usage.append(kw)))
    return f
