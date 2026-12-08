"""Service bulletins and "every fault finds its fix" (brief 108).

GET  /bulletins                               bulletins this company knows about, newest first (cursor)
POST /bulletins                               add one by hand
POST /bulletins/import                        a list of bulletins (JSON rows, or CSV text); all or nothing
POST /bulletins/match                         copy new OEM bulletins and match now (the nightly job does the same)
GET  /bulletin-alerts                         bulletin alerts across the company (open by default, cursor)
POST /bulletin-alerts/{match_id}/decision     a person acknowledges or dismisses one alert
GET  /machines/{id}/bulletins                 bulletin alerts on one machine (optionally for one fault code)
GET  /machines/{id}/fixes?code=               the troubleshoot ranking for a fault: OEM fault-code entries, then
                                              the plant's own fixes, then manual pages, each with why it ranks
                                              there (rules.fault_rank), plus the SOPs and bulletins for it

The ranking is a fixed rule with a cited policy; no LLM is called here. Nothing here says a part is compatible or
safe to install, and nothing writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Callable, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["bulletins"])
log = logging.getLogger("api.bulletins")

RANK_LABEL = "Rule ranking · OEM first, then plant fixes, then manual pages"
MAX_MANUALS = 5
MAX_PLANT_FIXES = 20
MAX_MANUAL_HITS = 20

Severity = Literal["info", "advisory", "urgent"]
AlertStatus = Literal["open", "acknowledged", "dismissed"]


# ---- schemas ---------------------------------------------------------------------------------------------------

class BulletinIn(BaseModel):
    oem: str = Field(min_length=1, max_length=200, description="Full name, as on the machine (\"Krones\")")
    title: str = Field(min_length=1, max_length=300)
    model: Optional[str] = Field(default=None, max_length=200)
    summary: Optional[str] = Field(default=None, max_length=4000)
    action: Optional[str] = Field(default=None, max_length=2000)
    url: Optional[str] = Field(default=None, max_length=2000, description="https link to the bulletin")
    severity: Severity = "advisory"
    published_on: Optional[date] = None
    firmware_fix: Optional[str] = Field(default=None, max_length=60, description="Firmware revision that fixes it")
    part_numbers: list[str] = Field(default_factory=list, max_length=200, description="Affected catalog numbers")
    fault_codes: list[str] = Field(default_factory=list, max_length=200, description="Fault codes it fixes")


class BulletinOut(BaseModel):
    id: UUID
    source: Literal["oem", "import", "manual"]
    oem_publication_id: Optional[UUID]
    oem: str
    model: Optional[str]
    title: str
    summary: Optional[str]
    action: Optional[str]
    url: Optional[str]
    severity: Severity
    published_on: Optional[date]
    firmware_fix: Optional[str]
    part_numbers: list[str]
    fault_codes: list[str]
    alert_text: str = Field(description="The line shown on an affected machine")
    created_at: datetime


class BulletinPage(BaseModel):
    items: list[BulletinOut]
    next_cursor: Optional[str] = None


class ImportIn(BaseModel):
    rows: Optional[list[dict[str, Any]]] = Field(default=None, max_length=2000)
    csv: Optional[str] = Field(default=None, max_length=2 * 1024 * 1024,
                               description="CSV text: oem, model, title, part_numbers (a|b), fault_codes (a;b) ...")

    @model_validator(mode="after")
    def _one(self):
        if (self.rows is None) == (self.csv is None):
            raise ValueError("give rows or csv")
        return self


class ImportErrorOut(BaseModel):
    row: int
    message: str


class BulletinImportOut(BaseModel):
    created: int
    items: list[BulletinOut]
    errors: list[ImportErrorOut] = Field(description="Every bad row; when any, nothing was imported")


class BulletinAlertOut(BaseModel):
    id: UUID
    machine_id: UUID
    machine_name: str
    line_id: Optional[UUID]
    matched_on: Literal["model", "part"]
    catalog_number: Optional[str] = Field(description="The affected part found on the machine")
    device_id: Optional[UUID]
    alert_text: str
    status: AlertStatus
    decided_at: Optional[datetime]
    created_at: datetime
    bulletin: BulletinOut


class BulletinAlertPage(BaseModel):
    items: list[BulletinAlertOut]
    next_cursor: Optional[str] = None


class BulletinDecisionIn(BaseModel):
    status: Literal["acknowledged", "dismissed"]


class MatchRunOut(BaseModel):
    synced_from_oem: int
    bulletins: int
    machines: int
    alerts_created: int


class RankedFixOut(BaseModel):
    position: int
    tier: Literal["oem", "plant", "manual"]
    kind: Literal["oem_fault_code", "plant_fix", "manual_page"]
    title: str
    detail: Optional[str]
    reason: str = Field(description="Why it ranks there")
    source: str
    ref: str
    origin: Optional[Literal["oem", "rule", "ai"]] = None
    document_id: Optional[str] = None
    page: Optional[int] = None
    quote: Optional[str] = None
    times_fixed: int = 0
    last_fixed_on: Optional[str] = None
    incident_ids: list[str] = Field(default_factory=list)


class FixSopOut(BaseModel):
    id: UUID
    title: str
    kind: str
    fault_code: Optional[str]
    version: int
    same_code: bool = Field(description="Written for this fault code (else a general SOP for the machine)")


class FixesOut(BaseModel):
    machine_id: UUID
    code: Optional[str]
    items: list[RankedFixOut]
    counts: dict[str, int]
    sops: list[FixSopOut]
    bulletins: list[BulletinAlertOut]
    policy_version: str
    source: str = Field(description="The cited ranking policy")
    label: str = RANK_LABEL


# ---- mapping (pure) ----------------------------------------------------------------------------------------------

def bulletin_out(b: Any) -> BulletinOut:
    return BulletinOut(id=b.id, source=b.source, oem_publication_id=b.oem_publication_id, oem=b.oem, model=b.model,
                       title=b.title, summary=b.summary, action=b.action, url=b.url, severity=b.severity,
                       published_on=b.published_on, firmware_fix=b.firmware_fix, part_numbers=list(b.part_numbers),
                       fault_codes=list(b.fault_codes), alert_text=b.alert_text, created_at=b.created_at)


def alert_out(m: Any) -> BulletinAlertOut:
    return BulletinAlertOut(id=m.id, machine_id=m.machine_id, machine_name=m.machine_name, line_id=m.line_id,
                    matched_on=m.matched_on, catalog_number=m.catalog_number, device_id=m.device_id,
                    alert_text=m.alert_text, status=m.status, decided_at=m.decided_at, created_at=m.created_at,
                    bulletin=bulletin_out(m.bulletin))


def _to_store(b: BulletinIn):
    import store.bulletins as sb

    return sb.BulletinIn(**b.model_dump())


class FixInputs:
    """What the ranking reads for one machine and code (``load_fix_inputs``); overridable in tests."""

    def __init__(self, *, oem=(), plant=(), manual=(), sops=(), bulletins=()):
        self.oem, self.plant, self.manual, self.sops, self.bulletins = list(oem), list(plant), list(manual), \
            list(sops), list(bulletins)


def _failed_tries(s, incident_id: UUID) -> int:
    import store.incidents as incidents

    return sum(1 for e in incidents.list_events(s, incident_id, kinds=["action", "check"])
               if e.result == "did_not_work" and e.superseded_by is None)


def _manual_hits(s, machine_id: UUID, code: str, tenant_id: str) -> list:
    """Pages of the machine's manuals whose text names the code (punctuation ignored). Best effort, bounded."""
    import re

    import store.fault_codes as fault_codes
    from jobqueue import get_documents
    from parser.documents import read_pdf
    from rules import fault_rank

    want = fault_rank.code_key(code)
    if not want:
        return []
    pattern = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\- ]{0,12}")
    out = []
    for m in fault_codes.machine_manuals(s, machine_id, limit=MAX_MANUALS):
        try:
            pdf = read_pdf(get_documents().get(m.storage_ref, tenant_id))
        except Exception as exc:  # noqa: BLE001 - an unreadable manual is skipped
            log.warning("fixes_manual_unreadable", extra={"error_class": type(exc).__name__})
            continue
        for p in pdf.pages:
            for line in p.lines:
                if any(fault_rank.code_key(tok) == want for tok in pattern.findall(line)):
                    out.append(fault_rank.ManualHit(str(m.document_id), m.filename or "Manual", p.number, line[:300]))
                    break
            if len(out) >= MAX_MANUAL_HITS:
                return out
    return out


def load_fix_inputs(s, machine_id: UUID, code: Optional[str], tenant_id: str) -> FixInputs:
    """Every source for one fault on one machine. Each section is best effort: a missing one means fewer items,
    never a failed answer (a missing or other-tenant machine is still a 404)."""
    import store
    import store.bulletins as sb
    import store.fault_codes as fault_codes
    import store.incidents as incidents
    import store.oem as oem
    import store.sops as sops
    from rules import fault_rank

    machine = store.machines.get(s, machine_id)

    def safe(fn: Callable[[], Any], default: Any) -> Any:
        try:
            return fn()
        except store.StoreNotFound:
            raise
        except Exception as exc:  # noqa: BLE001 - one missing source never fails the answer
            log.warning("fixes_section_failed", extra={"error_class": type(exc).__name__})
            return default

    entries = []
    if code:
        for f in safe(lambda: oem.machine_fault_codes(s, machine_id, code=code), []):
            entries.append(fault_rank.OemEntry(ref=str(f.publication_id), code=f.code, origin="oem",
                                               source_label=f"Published by {f.oem_name}", meaning=f.meaning,
                                               causes=tuple(f.causes), remedy=f.remedy, model=f.model))
        for f in safe(lambda: fault_codes.lookup(s, machine_id, code), []):
            entries.append(fault_rank.OemEntry(
                ref=str(f.id), code=f.code, origin=f.origin if f.origin in ("rule", "ai") else "rule",
                source_label=f.document_filename or "Manual", meaning=f.meaning, causes=tuple(f.causes),
                remedy=f.remedy, model=getattr(machine, "model", None),
                document_id=str(f.source_document_id) if f.source_document_id else None, page=f.page, quote=f.quote))
    plant = []
    for x in safe(lambda: incidents.list_similar(s, machine_id, code, None, limit=MAX_PLANT_FIXES), []):
        i = x.incident
        if not i.fix_text or i.status not in incidents.KNOWLEDGE_STATUSES:
            continue
        same_machine = i.machine_id == machine_id
        same_model = "Same machine" in x.reasons or any(r.startswith("Same model") for r in x.reasons)
        if not (same_machine or same_model):
            continue
        plant.append(fault_rank.PlantFix(
            incident_id=str(i.id), title=i.title, fault_code=i.fault_code, fix_text=i.fix_text,
            resolved_at=i.resolved_at or i.closed_at or i.updated_at, same_machine=same_machine,
            failed_tries=safe(lambda i=i: _failed_tries(s, i.id), 0)))
    manual = safe(lambda: _manual_hits(s, machine_id, code, tenant_id), []) if code else []
    sop_rows = safe(lambda: sops.for_fault(s, machine_id=machine_id, fault_code=code), [])
    alerts = safe(lambda: sb.for_machine(s, machine_id, fault_code=code) if code else sb.for_machine(s, machine_id), [])
    return FixInputs(oem=entries, plant=plant, manual=manual, sops=sop_rows, bulletins=alerts)


def get_fix_loader() -> Callable[[Any, UUID, Optional[str]], FixInputs]:
    """Overridable in tests. Returns (principal, machine_id, code) -> FixInputs."""
    def _load(principal, machine_id: UUID, code: Optional[str]) -> FixInputs:
        with tenant_db(principal) as s:
            return load_fix_inputs(s, machine_id, code, principal.tenant_id)
    return _load


def fixes_out(machine_id: UUID, code: Optional[str], inputs: FixInputs, limit: int) -> FixesOut:
    from rules import fault_rank

    r = fault_rank.rank(code, oem=inputs.oem, plant=inputs.plant, manual=inputs.manual, limit=limit)
    want = fault_rank.code_key(code)
    return FixesOut(
        machine_id=machine_id, code=r.code,
        items=[RankedFixOut(**{**i.__dict__, "incident_ids": list(i.incident_ids)}) for i in r.items],
        counts=dict(r.counts),
        sops=[FixSopOut(id=x.id, title=x.title, kind=x.kind, fault_code=x.fault_code, version=x.version,
                        same_code=bool(want and fault_rank.code_key(x.fault_code) == want)) for x in inputs.sops],
        bulletins=[alert_out(m) for m in inputs.bulletins], policy_version=r.policy_version, source=r.source)


# ---- routes ------------------------------------------------------------------------------------------------------

@router.get("/bulletins", response_model=BulletinPage)
def list_bulletins(cursor: Optional[str] = None, limit: int = Query(default=50, ge=1, le=500),
                   principal=Depends(require("plant:read"))) -> BulletinPage:
    import store.bulletins as sb

    with tenant_db(principal) as s:
        page = sb.list(s, cursor=cursor, limit=limit)
    return BulletinPage(items=[bulletin_out(b) for b in page.items], next_cursor=page.next_cursor)


@router.post("/bulletins", response_model=BulletinOut, status_code=201)
def create_bulletin(body: BulletinIn, principal=Depends(require("plant:write"))) -> BulletinOut:
    import store.bulletins as sb

    with tenant_db(principal) as s:
        return bulletin_out(sb.create(s, _to_store(body), source="manual"))


@router.post("/bulletins/import", response_model=BulletinImportOut)
def import_bulletins(body: ImportIn, principal=Depends(require("plant:write"))) -> BulletinImportOut:
    import store.bulletins as sb

    rows = body.rows if body.rows is not None else sb.parse_csv(body.csv or "")
    with tenant_db(principal) as s:
        got = sb.import_rows(s, rows)
    return BulletinImportOut(created=len(got.created), items=[bulletin_out(b) for b in got.created],
                     errors=[ImportErrorOut(row=r, message=m) for r, m in got.errors])


@router.post("/bulletins/match", response_model=MatchRunOut)
def match_now(principal=Depends(require("plant:write"))) -> MatchRunOut:
    import store.bulletins as sb

    with tenant_db(principal) as s:
        run = sb.run_match(s)
    return MatchRunOut(synced_from_oem=run.synced, bulletins=run.bulletins, machines=run.machines,
                       alerts_created=len(run.created))


@router.get("/bulletin-alerts", response_model=BulletinAlertPage)
def list_alerts(status: Optional[AlertStatus] = "open", cursor: Optional[str] = None,
                limit: int = Query(default=50, ge=1, le=500), principal=Depends(require("plant:read"))) -> BulletinAlertPage:
    import store.bulletins as sb

    with tenant_db(principal) as s:
        page = sb.list_matches(s, status=status, cursor=cursor, limit=limit)
    return BulletinAlertPage(items=[alert_out(m) for m in page.items], next_cursor=page.next_cursor)


@router.post("/bulletin-alerts/{match_id}/decision", response_model=BulletinAlertOut)
def decide_alert(match_id: UUID, body: BulletinDecisionIn, principal=Depends(require("plant:write"))) -> BulletinAlertOut:
    import store.bulletins as sb

    with tenant_db(principal) as s:
        return alert_out(sb.decide(s, match_id, body.status))


@router.get("/machines/{machine_id}/bulletins", response_model=BulletinAlertPage)
def machine_bulletins(machine_id: UUID, status: Optional[AlertStatus] = "open",
                      fault_code: Optional[str] = Query(default=None, max_length=40),
                      principal=Depends(require("plant:read"))) -> BulletinAlertPage:
    import store.bulletins as sb

    with tenant_db(principal) as s:
        got = sb.for_machine(s, machine_id, status=status, fault_code=fault_code)
    return BulletinAlertPage(items=[alert_out(m) for m in got])


@router.get("/machines/{machine_id}/fixes", response_model=FixesOut)
def machine_fixes(machine_id: UUID, code: Optional[str] = Query(default=None, max_length=40),
                  limit: int = Query(default=30, ge=1, le=100), principal=Depends(require("plant:read")),
                  loader=Depends(get_fix_loader)) -> FixesOut:
    code = (code or "").strip() or None
    if code is not None and not any(ch.isalnum() for ch in code):
        raise HTTPException(422, "A fault code needs letters or digits")
    return fixes_out(machine_id, code, loader(principal, machine_id, code), limit)


__all__ = ["FixInputs", "FixesOut", "RANK_LABEL", "alert_out", "bulletin_out", "fixes_out", "get_fix_loader",
           "load_fix_inputs", "router"]

# Old names, kept for imports (OpenAPI uses the prefixed names).
AlertOut = BulletinAlertOut
AlertPage = BulletinAlertPage
DecisionIn = BulletinDecisionIn
ImportOut = BulletinImportOut
