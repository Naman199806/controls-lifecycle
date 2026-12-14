"""A complete record for every machine (brief 197): nameplate, documents, fault codes, contacts, notes, change log.

Typed, linked or imported by a person; nothing is read from a PLC and nothing here decides compatibility.
The router is not registered in api.main yet (lead-owned): see the PR's integration notes.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["machine-record"])

DocKind = str


class ContactIn(BaseModel):
    role: str = Field(default="other", max_length=20)
    name: str = Field(min_length=1, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=60)
    email: Optional[str] = Field(default=None, max_length=160)


class DocumentOut(BaseModel):
    id: str
    kind: str
    title: str
    link: Optional[str] = None
    reference: Optional[str] = None
    added_by_name: Optional[str] = None
    created_at: datetime


class FaultCodeIn(BaseModel):
    code: str = Field(min_length=1, max_length=80)
    meaning: str = Field(min_length=1, max_length=500)
    usual_fix: Optional[str] = Field(default=None, max_length=1000)
    source: Optional[str] = Field(default=None, max_length=300)


class FaultCodeOut(FaultCodeIn):
    id: str


class RecordOut(BaseModel):
    machine_id: str
    vendor: Optional[str] = None
    model: Optional[str] = None
    catalog_number: Optional[str] = None
    serial_number: Optional[str] = None
    year_built: Optional[int] = None
    voltage: Optional[str] = None
    controller: Optional[str] = None
    firmware: Optional[str] = None
    contacts: list[ContactIn] = []
    notes: Optional[str] = None
    updated_by_name: Optional[str] = None
    updated_at: Optional[datetime] = None
    documents: list[DocumentOut] = []
    fault_codes: list[FaultCodeOut] = []


class RecordPatch(BaseModel):
    """Only the fields sent change; null clears. ``your_name`` is who is changing it (shown in the change log)."""
    your_name: Optional[str] = Field(default=None, max_length=120)
    vendor: Optional[str] = Field(default=None, max_length=120)
    model: Optional[str] = Field(default=None, max_length=120)
    catalog_number: Optional[str] = Field(default=None, max_length=120)
    serial_number: Optional[str] = Field(default=None, max_length=120)
    year_built: Optional[int] = Field(default=None, ge=1950, le=2100)
    voltage: Optional[str] = Field(default=None, max_length=60)
    controller: Optional[str] = Field(default=None, max_length=120)
    firmware: Optional[str] = Field(default=None, max_length=60)
    contacts: Optional[list[ContactIn]] = Field(default=None, max_length=20)
    notes: Optional[str] = Field(default=None, max_length=4000)

    def changes(self) -> dict:
        sent = self.model_dump(exclude_unset=True)
        sent.pop("your_name", None)
        return sent


class DocumentIn(BaseModel):
    your_name: Optional[str] = Field(default=None, max_length=120)
    kind: str = Field(max_length=20)
    title: str = Field(min_length=1, max_length=200)
    link: Optional[str] = Field(default=None, max_length=2000)
    reference: Optional[str] = Field(default=None, max_length=500)


class FaultCodesIn(BaseModel):
    your_name: Optional[str] = Field(default=None, max_length=120)
    items: list[FaultCodeIn] = Field(min_length=1, max_length=500)


class FaultCodesResult(BaseModel):
    added: int
    updated: int
    record: RecordOut


class CopyIn(BaseModel):
    your_name: Optional[str] = Field(default=None, max_length=120)
    source_machine_id: UUID


class ChangeOut(BaseModel):
    id: str
    kind: str
    field: str
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    changed_by_name: Optional[str] = None
    changed_at: datetime


class LineMachineRecord(BaseModel):
    machine_id: str
    name: str
    criticality: Optional[int] = None
    record: RecordOut


def record_out(r) -> RecordOut:
    return RecordOut(
        machine_id=str(r.machine_id), vendor=r.vendor, model=r.model, catalog_number=r.catalog_number,
        serial_number=r.serial_number, year_built=r.year_built, voltage=r.voltage, controller=r.controller,
        firmware=r.firmware, contacts=[ContactIn(**c) for c in r.contacts], notes=r.notes,
        updated_by_name=r.updated_by_name, updated_at=r.updated_at,
        documents=[DocumentOut(id=str(d.id), kind=d.kind, title=d.title, link=d.link, reference=d.reference,
                               added_by_name=d.added_by_name, created_at=d.created_at) for d in r.documents],
        fault_codes=[FaultCodeOut(id=str(c.id), code=c.code, meaning=c.meaning, usual_fix=c.usual_fix, source=c.source)
                     for c in r.fault_codes])


@router.get("/machines/{machine_id}/record", response_model=RecordOut)
def get_record(machine_id: UUID, principal=Depends(require("plant:read"))) -> RecordOut:
    from store import machine_record

    with tenant_db(principal) as s:
        return record_out(machine_record.get(s, machine_id))


@router.patch("/machines/{machine_id}/record", response_model=RecordOut)
def patch_record(machine_id: UUID, body: RecordPatch, principal=Depends(require("plant:write"))) -> RecordOut:
    from store import machine_record

    with tenant_db(principal) as s:
        return record_out(machine_record.update(s, machine_id, body.changes(), changed_by_name=body.your_name))


@router.post("/machines/{machine_id}/record/documents", status_code=201, response_model=RecordOut)
def add_document(machine_id: UUID, body: DocumentIn, principal=Depends(require("plant:write"))) -> RecordOut:
    from store import machine_record

    with tenant_db(principal) as s:
        machine_record.add_document(s, machine_id, kind=body.kind, title=body.title, link=body.link,
                                    reference=body.reference, added_by_name=body.your_name)
        return record_out(machine_record.get(s, machine_id))


@router.delete("/machine-record/documents/{document_id}", status_code=204)
def delete_document(document_id: UUID, your_name: Optional[str] = Query(default=None, max_length=120),
                    principal=Depends(require("plant:write"))) -> None:
    from store import machine_record

    with tenant_db(principal) as s:
        machine_record.remove_document(s, document_id, changed_by_name=your_name)


@router.post("/machines/{machine_id}/record/fault-codes", response_model=FaultCodesResult)
def upsert_fault_codes(machine_id: UUID, body: FaultCodesIn, principal=Depends(require("plant:write"))) -> FaultCodesResult:
    """Add or update fault codes by code (one, or an import of up to 500 rows)."""
    from store import machine_record

    with tenant_db(principal) as s:
        added, updated = machine_record.upsert_fault_codes(
            s, machine_id, [i.model_dump() for i in body.items], changed_by_name=body.your_name)
        return FaultCodesResult(added=added, updated=updated, record=record_out(machine_record.get(s, machine_id)))


@router.delete("/machine-record/fault-codes/{fault_code_id}", status_code=204)
def delete_fault_code(fault_code_id: UUID, your_name: Optional[str] = Query(default=None, max_length=120),
                      principal=Depends(require("plant:write"))) -> None:
    from store import machine_record

    with tenant_db(principal) as s:
        machine_record.remove_fault_code(s, fault_code_id, changed_by_name=your_name)


@router.post("/machines/{machine_id}/record/copy", response_model=RecordOut)
def copy_record(machine_id: UUID, body: CopyIn, principal=Depends(require("plant:write"))) -> RecordOut:
    """Copy the record of an identical machine (never its serial number, year or notes)."""
    from store import machine_record

    with tenant_db(principal) as s:
        return record_out(machine_record.copy_from(s, machine_id, body.source_machine_id, changed_by_name=body.your_name))


@router.get("/machines/{machine_id}/record/changes", response_model=list[ChangeOut])
def list_changes(machine_id: UUID, limit: int = Query(50, ge=1, le=200), principal=Depends(require("plant:read"))) -> list[ChangeOut]:
    from store import machine_record

    with tenant_db(principal) as s:
        return [ChangeOut(id=str(c.id), kind=c.kind, field=c.field, old_value=c.old_value, new_value=c.new_value,
                          changed_by_name=c.changed_by_name, changed_at=c.changed_at)
                for c in machine_record.changes(s, machine_id, limit=limit)]


@router.get("/lines/{line_id}/machine-records", response_model=list[LineMachineRecord])
def line_records(line_id: UUID, principal=Depends(require("plant:read"))) -> list[LineMachineRecord]:
    """Every machine of the line (most critical first, at most 200) with its record, for the completeness view."""
    from store import machine_record

    with tenant_db(principal) as s:
        return [LineMachineRecord(machine_id=str(m.id), name=m.name, criticality=m.criticality, record=record_out(r))
                for m, r in machine_record.for_line(s, line_id)]
