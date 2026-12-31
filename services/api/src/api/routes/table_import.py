"""Bring any table (brief 145): stop logs, work orders and production counts from an Excel sheet, a SQL Server
query result (saved as CSV or pasted as text), an MES report or a homegrown dashboard's export.

POST   /lines/{id}/table-import/preview   read the upload (or pasted text) as it is, propose a field for every
                                          column (saved mapping, then fixed rules, then the AI for what is left),
                                          and show the first 20 rows exactly as they will be stored, with every
                                          skipped row and why. Writes nothing.
POST   /lines/{id}/table-import           import with the mapping a person confirmed column by column, or with the
                                          source's saved mapping when the headers have not changed ("no
                                          questions"); saves the mapping for next week's export.
GET    /lines/{id}/table-mappings         the line's saved mappings (paged)
DELETE /table-mappings/{id}               forget one (the next upload of that source asks again)

We never connect to the plant's database: the plant gives us an export or a saved query result. Files are read
in memory with the safe readers of ``parser.tables`` and not kept; nothing in a file is executed. Fixed rules
(``rules.table_mapping``) place columns and read every value; the AI (``ai.features.table_mapping``) only
proposes fields for columns the rules could not place, with its reason, and a person confirms every column.
Stops land in the line's stop history (downtime_event) and, when the log says what fixed them, as resolved
incidents, so the pilot report and "seen before" read them like any other stop. Read-only toward PLCs, MES,
CMMS and the plant's database.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from parser.tables import MAX_BYTES, AnyTable, AnyTableFile, TableLimitError, read_pasted, read_tables
from pydantic import BaseModel, Field
from rules import table_mapping as tm

from ..db import tenant_db
from ..reading_choice import ReadingOut, readings_out
from ..deps import require

log = logging.getLogger("api.table_import")
router = APIRouter(tags=["table-import"])

TargetName = Literal["stops", "work_orders", "production"]
SavedStatus = Literal["none", "reused", "changed"]


# ---- schemas ---------------------------------------------------------------------------------------------

class TableImportSheetOut(BaseModel):
    name: Optional[str]
    data_rows: int
    header_rows: list[int]
    merged_header: bool


class TableImportUnreadableSheetOut(BaseModel):
    name: str
    why: str


class TableImportFileOut(BaseModel):
    filename: str
    file_type: str
    layout: Optional[str] = None
    sheet: Optional[str] = None
    sheets: list[TableImportSheetOut]
    unreadable_sheets: list[TableImportUnreadableSheetOut] = []


class TableImportFieldOut(BaseModel):
    name: str
    label: str
    help: str
    required: bool


class TableImportTargetOut(BaseModel):
    name: TargetName
    label: str


class TableImportColumnOut(BaseModel):
    index: int
    header: str
    field: Optional[str] = Field(None, description="proposed field; null = no rule placed it (kept as a note "
                                                     "unless a person chooses)")
    origin: Literal["saved", "header", "values", "unplaced", "ai", "person"]
    reason: str
    samples: list[str]
    warnings: list[str] = []


class TableImportSavedOut(BaseModel):
    status: SavedStatus
    id: Optional[UUID] = None
    source_name: Optional[str] = None
    confirmed_at: Optional[str] = None
    added_headers: list[str] = []
    removed_headers: list[str] = []


class TableImportReasonOut(BaseModel):
    code: str
    stage: Literal["file", "rules"]
    reason: str
    count: int
    rows: list[int]


class TableImportSummaryOut(BaseModel):
    data_rows: int
    imported: int
    skipped: int
    reasons: list[TableImportReasonOut]
    notes_columns: list[str]
    skipped_columns: list[str]


class TableImportMachineOut(BaseModel):
    raw: str
    machine: Optional[str]
    status: Literal["alias", "auto", "review", "none"]
    score: float
    rows: int


class TableImportDroppedOut(BaseModel):
    header: str
    field: str
    why: str


class TableImportAiOut(BaseModel):
    status: Literal["ok", "not_configured", "failed", "nothing_to_place", "not_asked"]
    label: Optional[str] = None
    message: Optional[str] = None
    dropped: list[TableImportDroppedOut] = []


class TableImportPreviewOut(BaseModel):
    readings: list[ReadingOut] = Field([], description="columns that could be read both ways")
    line_id: UUID
    line: str
    source_name: str
    file: TableImportFileOut
    target: TargetName
    target_reason: str
    targets: list[TableImportTargetOut]
    fields: list[TableImportFieldOut]
    columns: list[TableImportColumnOut]
    saved: TableImportSavedOut
    locale: str
    date_order: Literal["month_first", "day_first"]
    date_order_reason: str
    duration_units: dict[str, str] = {}
    missing: list[str]
    needs: list[str] = Field([], description="options the import still needs, e.g. ideal_cycle_seconds")
    ready: bool = Field(description="the import can run with this mapping as it is")
    no_questions: bool = Field(description="a saved mapping fits these headers: nothing to confirm")
    preview_rows: list[dict[str, Any]]
    summary: TableImportSummaryOut
    machines: list[TableImportMachineOut]
    ai: TableImportAiOut
    method: str = tm.METHOD_VERSION


class TableImportResultOut(BaseModel):
    line_id: UUID
    source_name: str
    target: TargetName
    import_id: UUID
    imported: int
    matched_machines: int
    incidents_created: int
    machines_to_review: list[TableImportMachineOut]
    summary: TableImportSummaryOut
    mapping_id: Optional[UUID] = None
    saved: Literal["new", "updated", "reused", "not_saved"]
    used_saved_mapping: bool


class TableImportMappingOut(BaseModel):
    id: UUID
    source_name: str
    target: TargetName
    headers: list[str]
    mapping: dict[str, str]
    options: dict[str, Any]
    confirmed_at: str
    use_count: int
    last_used_at: Optional[str] = None
    last_summary: Optional[dict[str, Any]] = None


class TableImportMappingPage(BaseModel):
    items: list[TableImportMappingOut]
    next_cursor: Optional[str] = None


# ---- dependencies ----------------------------------------------------------------------------------------

def _repo():
    from store import table_mappings

    return table_mappings


def _aliases(s: Any, line_id: UUID) -> dict[str, str]:
    from store import failure_codes

    return failure_codes.aliases_for_line(s, line_id)


def get_table_mapping_llm():
    """The provider, or None when none is configured (a person then chooses every unplaced column)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.table_mapping import FEATURE

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


# ---- reading ---------------------------------------------------------------------------------------------

def _read_upload(file: Optional[UploadFile], text: Optional[str]) -> AnyTableFile:
    try:
        if file is not None:
            data = file.file.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise HTTPException(413, f"files above {MAX_BYTES // (1024 * 1024)} MB are not read; split the export")
            return read_tables(data, (file.filename or "upload")[:200])
        if text and text.strip():
            if len(text.encode("utf-8")) > MAX_BYTES:
                raise HTTPException(413, f"pasted text above {MAX_BYTES // (1024 * 1024)} MB is not read")
            return read_pasted(text)
    except TableLimitError as exc:
        raise HTTPException(413, str(exc)) from None
    raise HTTPException(422, "upload a file (CSV, TSV, XLSX) or paste the query result as text")


def _mapping_in(raw: Optional[str]) -> Optional[dict[str, str]]:
    if raw is None or not raw.strip():
        return None
    try:
        m = json.loads(raw)
    except ValueError:
        raise HTTPException(422, "mapping must be a JSON object of header -> field") from None
    if not isinstance(m, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in m.items()):
        raise HTTPException(422, "mapping must be a JSON object of header -> field")
    return m


def _units_in(raw: Optional[str]) -> dict[str, str]:
    if not raw:
        return {}
    try:
        u = json.loads(raw)
    except ValueError:
        raise HTTPException(422, "duration_units must be a JSON object of header -> unit") from None
    ok = {"seconds", "minutes", "hours", "days"}
    if not isinstance(u, dict) or not all(isinstance(v, str) and v in ok for v in u.values()):
        raise HTTPException(422, f"duration units are one of {', '.join(sorted(ok))}")
    return {str(k): v for k, v in u.items()}


def _locale(given: Optional[str], saved: Any, tenant_default: str) -> str:
    if given and given.strip():
        return given.strip()[:20]
    if saved is not None and saved.options.get("locale"):
        return str(saved.options["locale"])
    return "es" if tenant_default == "es" else "en-US"


# ---- the pure builder ------------------------------------------------------------------------------------

def _file_out(f: AnyTableFile, t: AnyTable) -> TableImportFileOut:
    return TableImportFileOut(
        filename=f.filename, file_type=f.file_type, layout=t.layout, sheet=t.sheet,
        sheets=[TableImportSheetOut(name=x.sheet, data_rows=len(x.rows), header_rows=list(x.header_rows),
                                    merged_header=x.merged_header) for x in f.tables],
        unreadable_sheets=[TableImportUnreadableSheetOut(name=n, why=w) for n, w in f.unreadable_sheets])


def _summary_out(conv: tm.Conversion) -> TableImportSummaryOut:
    return TableImportSummaryOut(**conv.summary())


def _machines_out(ms: dict[str, tm.MachineMatch]) -> list[TableImportMachineOut]:
    order = {"none": 0, "review": 1, "auto": 2, "alias": 3}
    return [TableImportMachineOut(raw=m.raw, machine=m.machine, status=m.status, score=m.score, rows=m.rows)
            for m in sorted(ms.values(), key=lambda m: (order[m.status], -m.rows, m.raw))]


def _raw_machines(conv: tm.Conversion) -> list[Optional[str]]:
    if conv.target == "work_orders":
        return [o.asset_ref for o in conv.work_orders]
    return [r.machine for r in conv.records]


def _saved_state(saved: Any, t: AnyTable, target: str) -> tuple[SavedStatus, TableImportSavedOut]:
    if saved is None:
        return "none", TableImportSavedOut(status="none")
    sig = tm.header_signature(t.headers)
    status: SavedStatus = "reused" if saved.signature == sig and saved.target == target else "changed"
    return status, TableImportSavedOut(
        status=status, id=saved.id, source_name=saved.source_name, confirmed_at=saved.confirmed_at.isoformat(),
        added_headers=[h for h in t.headers if h not in saved.headers],
        removed_headers=[h for h in saved.headers if h not in t.headers])


def build_preview(*, f: AnyTableFile, sheet: Optional[str], line_id: Any, line: str, machines: list[tuple[str, str]],
                  aliases: dict[str, str], source_name: str, target: Optional[str], locale: str, saved: Any,
                  person: Optional[dict[str, str]], llm: Any, use_ai: bool,
                  ideal_cycle_seconds: Optional[float], duration_units: dict[str, str],
                  decimal: Optional[str] = None, date_order: Optional[str] = None
                  ) -> tuple[TableImportPreviewOut, Any]:
    """The preview, from what was read and what the line has. Pure apart from the optional AI call."""
    t = f.sheet(sheet)
    detected, why = tm.detect_target(t)
    tgt = target or (saved.target if saved is not None and saved.signature == tm.header_signature(t.headers)
                     else detected)
    if tgt != detected and target:
        why = f"chosen by a person (the headers suggested {tm.TARGET_LABELS[detected].lower()})"
    status, saved_out = _saved_state(saved, t, tgt)
    names = [n for _, n in machines]
    p = tm.propose_mapping(t, tgt, machines=names, locale=locale,
                           saved=saved.mapping if status == "reused" else None,
                           saved_reason=f"saved mapping for {saved.source_name!r}, confirmed "
                                        f"{saved.confirmed_at.date().isoformat()}" if status == "reused" else "")
    cols = list(p.columns)
    if status == "changed":                       # hint from the old mapping, still to be confirmed
        for i, c in enumerate(cols):
            old = saved.mapping.get(c.header)
            if c.field is None and old:
                cols[i] = tm.ColumnProposal(c.index, c.header, old, "saved",
                                            "mapped this way before; the headers changed, so confirm it", c.samples,
                                            c.warnings)
    ai_out = TableImportAiOut(status="not_asked")
    usage = None
    unplaced = [c for c in cols if c.field is None]
    if unplaced and use_ai and status != "reused":
        from ai.features.table_mapping import ColumnIn, FieldChoice, propose_columns

        taken = [c.field for c in cols if c.field and c.field not in (tm.NOTES, tm.SKIP)]
        fields = [FieldChoice(n, tm.FIELD_LABELS[n], tm.FIELD_HELP.get(n, "")) for n in tm.fields_for(tgt)]
        t0 = time.monotonic()
        got = propose_columns(llm, target_label=tm.TARGET_LABELS[tgt], fields=fields,
                              columns=[ColumnIn(c.header, c.samples) for c in unplaced], taken=taken)
        usage = (got.model, got.usage, int((time.monotonic() - t0) * 1000))
        by = {a.header: a for a in got.columns}
        for i, c in enumerate(cols):
            if c.field is None and c.header in by:
                cols[i] = tm.ColumnProposal(c.index, c.header, by[c.header].field, "ai",
                                            f"AI: {by[c.header].reason}", c.samples, c.warnings)
        ai_out = TableImportAiOut(status=got.ai_status, label=got.label, message=got.message,
                                  dropped=[TableImportDroppedOut(header=d.header, field=d.field, why=d.why)
                                           for d in got.dropped])
    if person:                                     # a person's choices so far win
        for i, c in enumerate(cols):
            if c.header in person:
                cols[i] = tm.ColumnProposal(c.index, c.header, person[c.header], "person", "chosen by a person",
                                            c.samples, c.warnings)
    mapping = {c.header: c.field or tm.NOTES for c in cols}
    placed = {f for f in mapping.values()}
    missing = tm.missing_for(tgt, placed)
    conv, rows_out, ms, needs, ready = None, [], {}, [], False
    try:
        idx = tm.check_mapping(t.headers, mapping, tgt)
        conv = tm.convert(t, tgt, idx, locale=locale, line_name=line, source_name=source_name,
                          duration_units=duration_units, decimal=decimal, date_order=date_order)
        ms = tm.match_machines(_raw_machines(conv), machines, aliases)
        if tgt == "production" and "ideal_cycle_seconds" not in placed and "ideal_rate_per_hour" not in placed \
                and not ideal_cycle_seconds:
            needs.append("ideal_cycle_seconds")
        rows_out = tm.preview_rows(conv, machines=ms, ideal_cycle_seconds=ideal_cycle_seconds)
        ready = not needs
    except tm.MappingInvalid as exc:
        if not missing:
            missing = exc.missing or [str(exc)]
    if conv is None:
        conv = tm.Conversion(target=tgt, data_rows=len(t.rows))
        conv.skipped = [tm.RowSkip(s.row, s.code, s.reason, "file") for s in t.skipped]
    out = TableImportPreviewOut(
        line_id=line_id, line=line, source_name=source_name, file=_file_out(f, t), target=tgt, target_reason=why,
        targets=[TableImportTargetOut(name=x, label=tm.TARGET_LABELS[x]) for x in tm.TARGETS],
        fields=[TableImportFieldOut(name=n, label=tm.FIELD_LABELS[n], help=tm.FIELD_HELP.get(n, ""),
                                    required=any(n in g for g in tm.REQUIRED[tgt])) for n in tm.fields_for(tgt)],
        columns=[TableImportColumnOut(index=c.index, header=c.header, field=c.field, origin=c.origin, reason=c.reason,
                                      samples=list(c.samples), warnings=list(c.warnings)) for c in cols],
        saved=saved_out, locale=locale, date_order=conv.date_order if conv.data_rows else p.date_order,
        date_order_reason=p.date_order_reason, duration_units=conv.duration_units, missing=missing, needs=needs,
        ready=ready and not missing, no_questions=status == "reused" and ready and not person,
        readings=readings_out(conv.readings), preview_rows=rows_out, summary=_summary_out(conv), machines=_machines_out(ms), ai=ai_out)
    return out, usage


# ---- routes ----------------------------------------------------------------------------------------------

@router.post("/lines/{line_id}/table-import/preview", response_model=TableImportPreviewOut)
def preview_table(line_id: UUID, file: Optional[UploadFile] = File(None), text: Optional[str] = Form(None),
                  source_name: Optional[str] = Form(None), target: Optional[TargetName] = Form(None),
                  sheet: Optional[str] = Form(None), locale: Optional[str] = Form(None),
                  mapping: Optional[str] = Form(None), use_ai: bool = Form(True),
                  ideal_cycle_seconds: Optional[float] = Form(None, gt=0, le=86400),
                  duration_units: Optional[str] = Form(None), decimal: Optional[Literal[".", ","]] = Form(None),
                  date_order: Optional[Literal["month_first", "day_first"]] = Form(None),
                  principal=Depends(require("ingest:write")), llm=Depends(get_table_mapping_llm)
                  ) -> TableImportPreviewOut:
    f = _read_upload(file, text)
    person = _mapping_in(mapping)
    units = _units_in(duration_units)
    repo = _repo()
    with tenant_db(principal) as s:
        ctx = repo.line_context(s, line_id)
        name = (source_name or f.filename).strip()[:120] or f.filename
        saved = repo.for_source(s, ctx.line_id, name)
        aliases = _aliases(s, ctx.line_id)
    loc = _locale(locale, saved, ctx.default_locale)
    out, usage = build_preview(f=f, sheet=sheet, line_id=ctx.line_id, line=ctx.line, machines=ctx.machines,
                               aliases=aliases, source_name=name, target=target, locale=loc, saved=saved,
                               person=person, llm=llm, use_ai=use_ai and principal.has_scope("ai:use"),
                               ideal_cycle_seconds=ideal_cycle_seconds,
                               duration_units=units, decimal=decimal or (saved and saved.options.get("decimal")),
                               date_order=date_order or (saved and saved.options.get("date_order")))
    if usage:
        _log_usage(principal, *usage)
    return out


@router.post("/lines/{line_id}/table-import", response_model=TableImportResultOut, status_code=201)
def import_table(line_id: UUID, file: Optional[UploadFile] = File(None), text: Optional[str] = Form(None),
                 source_name: Optional[str] = Form(None), target: Optional[TargetName] = Form(None),
                 sheet: Optional[str] = Form(None), locale: Optional[str] = Form(None),
                 mapping: Optional[str] = Form(None), save_mapping: bool = Form(True),
                 ideal_cycle_seconds: Optional[float] = Form(None, gt=0, le=86400),
                 duration_units: Optional[str] = Form(None), decimal: Optional[Literal[".", ","]] = Form(None),
                 date_order: Optional[Literal["month_first", "day_first"]] = Form(None),
                 principal=Depends(require("ingest:write"))) -> TableImportResultOut:
    f = _read_upload(file, text)
    person = _mapping_in(mapping)
    units = _units_in(duration_units)
    repo = _repo()
    with tenant_db(principal) as s:
        ctx = repo.line_context(s, line_id)
        name = (source_name or f.filename).strip()[:120] or f.filename
        saved = repo.for_source(s, ctx.line_id, name)
        sheet = sheet or (saved.options.get("sheet") if saved is not None else None)
        try:
            t = f.sheet(sheet)
        except Exception:  # noqa: BLE001 - the saved sheet is gone: take the biggest one
            t = f.sheet(None)
        loc = _locale(locale, saved, ctx.default_locale)
        sig = tm.header_signature(t.headers)
        used_saved = False
        if person is None:
            if saved is None or saved.signature != sig or (target and target != saved.target):
                raise HTTPException(409, "confirm the columns first: this source has no saved mapping for these "
                                         "headers (preview it, then import with the mapping)")
            person, tgt, used_saved = dict(saved.mapping), saved.target, True
            units = units or dict(saved.options.get("duration_units") or {})
            ideal_cycle_seconds = ideal_cycle_seconds or saved.options.get("ideal_cycle_seconds")
        else:
            tgt = target or tm.detect_target(t)[0]
        try:
            idx = tm.check_mapping(t.headers, person, tgt)
        except tm.MappingInvalid as exc:
            raise HTTPException(422, str(exc)) from None
        kept = saved.options if saved is not None else {}
        chose = bool(decimal or date_order)
        decimal, date_order = decimal or kept.get("decimal"), date_order or kept.get("date_order")
        conv = tm.convert(t, tgt, idx, locale=loc, line_name=ctx.line, source_name=name, duration_units=units,
                          decimal=decimal, date_order=date_order)
        ms = tm.match_machines(_raw_machines(conv), ctx.machines, _aliases(s, ctx.line_id))
        ids = {raw: m.machine_id for raw, m in ms.items() if m.machine_id}
        skipped = [(x.row, x.reason) for x in conv.skipped]
        colmap = {h: person[h] for h in t.headers}
        if tgt == "stops":
            events = [r.as_downtime_event(ctx.line) for r in conv.stops]
            incidents = [repo.StopIncident(e, (r.reason or r.fault_code or "Stop")[:200], r.action)
                         for r, e in zip(conv.stops, events) if r.action and not r.planned]
            res = repo.save_stops(s, ctx.line_id, filename=name, file_type=f.file_type, column_map=colmap,
                                  events=events, skipped=skipped, data_rows=len(t.rows), machine_ids=ids,
                                  incidents=incidents)
        elif tgt == "production":
            placed = set(person.values())
            if not ideal_cycle_seconds and not placed & {"ideal_cycle_seconds", "ideal_rate_per_hour"}:
                raise HTTPException(422, "give the ideal cycle time (seconds per part at rated speed) or map a "
                                         "column to it")
            if any(c.ideal_cycle_seconds is None for c in conv.counts) and not ideal_cycle_seconds:
                raise HTTPException(422, "some rows have no ideal cycle time: give one for the whole source")
            runs = [c.as_production_run(ctx.line, ideal_cycle_seconds or 0) for c in conv.counts]
            res = repo.save_counts(s, ctx.line_id, filename=name, file_type=f.file_type, column_map=colmap,
                                   runs=runs, skipped=skipped, data_rows=len(t.rows), machine_ids=ids)
        else:
            res = repo.save_work_orders(s, ctx.line_id, filename=name, column_map=colmap, orders=conv.work_orders,
                                        skipped=skipped, data_rows=len(t.rows), machine_ids=ids)
        summary = conv.summary()
        mapping_id, saved_status = None, "not_saved"
        if save_mapping:
            opts = {"locale": loc, "sheet": t.sheet, "duration_units": units}
            if ideal_cycle_seconds:
                opts["ideal_cycle_seconds"] = ideal_cycle_seconds
            opts.update({k: v for k, v in (("decimal", decimal), ("date_order", date_order)) if v})
            if used_saved and not chose:
                m = saved
            else:
                m = repo.save(s, ctx.line_id, source_name=name, target=tgt, signature=sig, headers=t.headers,
                              mapping=colmap, options=opts)
            repo.mark_used(s, m.id, {"imported": summary["imported"], "skipped": summary["skipped"],
                                     "import_id": str(res.import_id)})
            mapping_id, saved_status = m.id, "reused" if used_saved else "updated" if saved is not None else "new"
    log.info("table_import", extra={"event": "table_import", "target": tgt, "rows": summary["imported"]})
    return TableImportResultOut(
        line_id=ctx.line_id, source_name=name, target=tgt, import_id=res.import_id, imported=res.imported,
        matched_machines=res.matched, incidents_created=res.incidents_created,
        machines_to_review=[m for m in _machines_out(ms) if m.status in ("review", "none")],
        summary=TableImportSummaryOut(**summary), mapping_id=mapping_id, saved=saved_status,
        used_saved_mapping=used_saved)


def _mapping_out(m: Any) -> TableImportMappingOut:
    return TableImportMappingOut(id=m.id, source_name=m.source_name, target=m.target, headers=m.headers,
                                 mapping=m.mapping, options=m.options, confirmed_at=m.confirmed_at.isoformat(),
                                 use_count=m.use_count,
                                 last_used_at=m.last_used_at.isoformat() if m.last_used_at else None,
                                 last_summary=m.last_summary)


@router.get("/lines/{line_id}/table-mappings", response_model=TableImportMappingPage)
def list_mappings(line_id: UUID, cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                  principal=Depends(require("plant:read"))) -> TableImportMappingPage:
    with tenant_db(principal) as s:
        page = _repo().list_for_line(s, line_id, cursor=cursor, limit=limit)
    return TableImportMappingPage(items=[_mapping_out(m) for m in page.items], next_cursor=page.next_cursor)


@router.delete("/table-mappings/{mapping_id}", status_code=204)
def delete_mapping(mapping_id: UUID, principal=Depends(require("ingest:write"))) -> Response:
    with tenant_db(principal) as s:
        _repo().delete(s, mapping_id)
    return Response(status_code=204)
